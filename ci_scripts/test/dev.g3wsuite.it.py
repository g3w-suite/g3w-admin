"""
Test your local Django admin static files (development) against a remote server (production)
"""

import sys, glob

from playwright.sync_api import sync_playwright

SERVER_URL = 'https://dev.g3wsuite.it/'

def main():
    print("Starting script")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context()
        page = context.new_page()

        errors = []

        def log_error(message):
            errors.append(message)
            print(f"Browser error: {message}", flush=True)

        page.on('pageerror', lambda error: log_error(error.stack or error.message))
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
    main()