"""
Test your local Django admin static files (development) against a remote server (production)
"""

import glob
import re
import sys
from itertools import islice

from playwright.sync_api import sync_playwright

SERVER_URL = 'https://dev.g3wsuite.it/'


def log_source_context(stack, local_assets):
    for url, line_number, column_number in re.findall(
        r'(https?://[^\s)]+?):(\d+):(\d+)(?=\s|\)|$)', stack
    ):
        local_path = local_assets.get(url.split('?')[0])
        if not local_path:
            print(f"No local source for {url}", flush=True)
            continue

        line_number, column_number = int(line_number), int(column_number)
        if line_number < 1 or column_number < 1:
            print(f"No source at {local_path}:{line_number}:{column_number}", flush=True)
            continue
        try:
            with open(local_path, encoding='utf-8') as source:
                line = next(islice(source, line_number - 1, line_number), '').rstrip('\r\n')
        except (OSError, UnicodeError) as error:
            print(f"Cannot read source {local_path}: {error}", flush=True)
            continue
        if not line or column_number > len(line.encode('utf-16-le')) // 2 + 1:
            print(f"No source at {local_path}:{line_number}:{column_number}", flush=True)
            continue

        column = len(line.encode('utf-16-le')[:2 * (column_number - 1)].decode('utf-16-le', errors='replace'))
        start = max(0, column - 80)
        excerpt = line[start:column + 120]
        print(f"Source {local_path}:{line_number}:{column_number}:\n{excerpt}\n{' ' * (column - start)}^", flush=True)


def main():
    print("Starting script")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context()
        page = context.new_page()

        errors = []
        local_assets = {}

        def log_error(message):
            errors.append(message)
            print(f"Browser error: {message}", flush=True)

        def log_page_error(error):
            stack = error.stack or error.message
            log_error(stack)
            log_source_context(stack, local_assets)

        page.on('pageerror', log_page_error)
        page.on('console', lambda msg: log_error(msg.text) if msg.type == 'error' else None)
        page.on('requestfailed', lambda request: print(
            f"Request failed: {request.method} {request.url.split('?')[0]}: {request.failure}", flush=True
        ))
        page.on('response', lambda response: print(
            f"HTTP {response.status}: {response.url.split('?')[0]}", flush=True
        ) if response.status >= 400 else None)

        # replace remote static files with local ones
        def handle_route(route, request):
            # Use Django-like logic: find the file in any **/static/** location
            relative_path = request.url.split(SERVER_URL)[1].split('?')[0] # Remove query string from URL
            matches = glob.glob('**/' + relative_path, recursive=True)
            if matches:
                local_path = matches[0]  # Take the first match
                local_assets[request.url.split('?')[0]] = local_path
                print(f"Intercepting: {request.url} -> {local_path}")
                route.fulfill(path=local_path)
            else:
                print(f"Not found locally: {relative_path}")
                route.continue_()

        page.route('**/static/**', handle_route)

        print("Going to page")
        response = page.goto(SERVER_URL + '/map/expression/')
        if response:
            print(f"Page response: HTTP {response.status}, {page.url.split('?')[0]}")

        print("Waiting for g3w")
        # Wait for g3w JS to load
        page.wait_for_function("() => typeof window.g3w !== 'undefined'", timeout=15000)

        print("Waiting for plugins")
        # wait for all plugins loaded
        page.wait_for_function("() => window.g3w.app.isready && 0 === window.g3w.state.plugins.length", timeout=30000)
        editing = page.evaluate("() => !!window.g3w.app.getPlugin('editing')")

        print("Checking editing plugin")
        # ASSERT: editing plugin is loaded
        if not editing:
            errors.append("g3w.app.getPlugin('editing') is UNDEFINED")

        print("Dumping errors")
        # dump errors
        if errors:
            print('Errors:', errors)
            sys.exit(1)

        print("Script completed successfully")
        context.close()
        browser.close()

if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        import contextlib
        import io
        import tempfile
        import unittest
        from pathlib import Path

        class SourceContextTests(unittest.TestCase):
            def test_stack_frame_logs_local_source_and_column(self):
                with tempfile.TemporaryDirectory() as directory:
                    source = Path(directory) / 'app.js'
                    source.write_text('first line\nconst x = "\U0001f600"; missing();\n', encoding='utf-8')
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        log_source_context(
                            'ReferenceError: missing is not defined\n    at https://example.test/app.js:2:17',
                            {'https://example.test/app.js': str(source)},
                        )
                    self.assertIn(
                        f'Source {source}:2:17:\nconst x = "\U0001f600"; missing();\n               ^',
                        output.getvalue(),
                    )

            def test_missing_local_source_is_reported(self):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    log_source_context('    at https://example.test/app.js:1:1', {})
                self.assertIn('No local source for https://example.test/app.js', output.getvalue())

        unittest.main(argv=[sys.argv[0]])
    else:
        main()