# coding=utf-8
""""Main test API for qtimeseries module

.. note:: This program is free software; you can redistribute it and/or modify
    it under the terms of the Mozilla Public License 2.0.

"""

__author__ = 'lorenzetti@gis3w.it'
__date__ = '2020-12-02'
__copyright__ = 'Copyright 2015 - 2021, Gis3w'

from django.urls import reverse
from .base import QTimeSeriesBaseTest
import json
import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from qgis.PyQt.QtCore import QDate, QDateTime, Qt
from qgis.PyQt.QtGui import QImage
from qgis.core import Qgis
from qdjango.apps import get_qgs_project

from qtimeseries.receivers import add_qtimeseries


class QTimeSeriesAPITestAPI(QTimeSeriesBaseTest):
    def test_feature_visibility_with_geopackage_temporal_ranges(self):
        instance = self.project_start_end_fields.instance
        project = get_qgs_project(instance.qgis_file.path)
        layer = project.mapLayers()[instance.layer_set.first().qgs_layer_id]
        temporal = layer.temporalProperties()
        original_mode = temporal.limitMode()
        url = reverse('OWS:ows', kwargs={
            'group_slug': instance.group.slug, 'project_type': 'qdjango', 'project_id': instance.pk
        })
        self.assertTrue(self.client.login(username='admin01', password='admin01'))

        def visible(time):
            response = self.client.get(url, {
                'SERVICE': 'WMS', 'REQUEST': 'GetMap', 'VERSION': '1.3.0',
                'LAYERS': layer.id(), 'STYLES': '', 'CRS': 'EPSG:3857',
                'BBOX': '1381092,5136430,1401092,5156430',
                'WIDTH': '64', 'HEIGHT': '64', 'FORMAT': 'image/png',
                'TRANSPARENT': 'TRUE', 'TIME': time,
            })
            self.assertEqual(response.status_code, 200, response.content[:1000])
            image = QImage.fromData(response.content)
            self.assertFalse(image.isNull())
            return any(image.pixelColor(x, y).alpha() for x in range(64) for y in range(64))

        try:
            for mode in (
                Qgis.VectorTemporalLimitMode.IncludeBeginExcludeEnd,
                Qgis.VectorTemporalLimitMode.IncludeBeginIncludeEnd,
            ):
                temporal.setLimitMode(mode)
                # GeoPackage provider comparisons can differ at exact UTC boundaries.
                for time, expected in (
                    ('2019-12-31T23:59:59Z', False),
                    ('2020-01-01T00:00:01Z', True),
                    ('2020-06-01T00:00:00Z', True),
                    ('2020-12-31T23:59:58Z', True),
                    ('2021-01-01T00:00:00Z', False),
                    ('2020-06-01T00:00:00.000Z/2020-06-02T23:59:59.999Z', True),
                ):
                    with self.subTest(mode=mode, time=time):
                        self.assertEqual(visible(time), expected)
        finally:
            temporal.setLimitMode(original_mode)
            self.client.logout()

    @patch('qtimeseries.receivers.get_qgis_layer')
    def test_temporal_bounds_are_utc(self, get_qgis_layer):
        layer = SimpleNamespace(temporal_properties=json.dumps({
            'mode': 'FeatureDateTimeStartAndEndFromFields',
            'start_field': 'start_time',
            'end_field': 'end_time',
        }))
        qgs_layer = get_qgis_layer.return_value
        qgs_layer.minimumValue.return_value = QDate(2020, 1, 1)
        qgs_layer.maximumValue.return_value = QDateTime.fromString(
            '2020-01-02T03:04:05.123+02:00', Qt.DateFormat.ISODateWithMs
        )

        result = add_qtimeseries(None, layer=layer)['values']['qtimeseries']

        self.assertEqual(result['start_date'], '2020-01-01T00:00:00Z')
        self.assertEqual(result['end_date'], '2020-01-02T01:04:05.123000Z')

        qgs_layer.minimumValue.return_value = QDateTime.fromString(
            '2020-01-01T03:04:05', Qt.DateFormat.ISODate
        )
        result = add_qtimeseries(None, layer=layer)['values']['qtimeseries']
        self.assertEqual(result['start_date'], '2020-01-01T03:04:05Z')

    @patch('qtimeseries.receivers.get_qgis_layer')
    def test_start_and_end_fields_require_both_dates(self, get_qgis_layer):
        for start_date, end_date in ((QDate(2020, 1, 1), None), (None, QDate(2020, 12, 31))):
            with self.subTest(start_date=start_date, end_date=end_date):
                qgs_layer = Mock()
                qgs_layer.minimumValue.return_value = start_date
                qgs_layer.maximumValue.return_value = end_date
                get_qgis_layer.return_value = qgs_layer
                layer = SimpleNamespace(temporal_properties=json.dumps({
                    'mode': 'FeatureDateTimeStartAndEndFromFields',
                    'start_field': 'start_time',
                    'end_field': 'end_time',
                }))

                result = add_qtimeseries(None, layer=layer)

                self.assertNotIn('qtimeseries', result['values'])

    def test_start_and_end_fields_dates(self):
        response = self._testApiCall(
            'group-project-map-config',
            args=[self.project_group.slug, 'qdjango',
                  self.project_start_end_fields.instance.pk]
        )
        qtimeseries = json.loads(response.content)['layers'][0]['qtimeseries']

        self.assertEqual(qtimeseries['mode'], 'FeatureDateTimeStartAndEndFromFields')
        self.assertEqual(qtimeseries['start_field'], 'start_time')
        self.assertEqual(qtimeseries['end_field'], 'end_time')
        self.assertEqual(qtimeseries['start_date'], '2020-01-01T00:00:00Z')
        self.assertEqual(qtimeseries['end_date'], '2026-05-31T23:59:59Z')

    def test_initconfig_plugin_start(self):
        """Test data added to API client config"""

        response = self._testApiCall('group-map-config',
                      args=[self.project_group.slug, 'qdjango', self.project_raster.instance.pk])

        jcontent = json.loads(response.content)

        # check qplotly into plugins section
        self.assertTrue('qtimeseries' in jcontent['plugins'])

        plugin = jcontent['plugins']['qtimeseries']

        self.assertEqual(plugin['gid'], 'qdjango:{}'.format(
            self.project_raster.instance.pk))

        self.assertEqual(len(plugin['layers']), 0)

    def test_config_rest_client(self):
        """
        Test config API REST
        """

        response = self._testApiCall('group-project-map-config',
                                     args=[self.project_group.slug, 'qdjango', self.project_raster.instance.pk])

        jcontent = json.loads(response.content)
        self.assertEqual(len(jcontent['layers']), 1)
        self.assertTrue('qtimeseries' in jcontent['layers'][0])

        qts = jcontent['layers'][0]['qtimeseries']
        self.assertEqual(qts["mode"], "MeshTemporalRangeFromDataProvider")
        self.assertEqual(qts["start_date"], "1948-01-01T00:00:00Z")
        self.assertEqual(qts["end_date"], "2022-02-01T00:00:00Z")

        response = self._testApiCall('group-project-map-config',
                                     args=[self.project_group.slug, 'qdjango', self.project_raster_2.instance.pk])

        jcontent = json.loads(response.content)
        self.assertEqual(len(jcontent['layers']), 1)
        self.assertTrue('qtimeseries' in jcontent['layers'][0])

        qts = jcontent['layers'][0]['qtimeseries']
        self.assertEqual(qts["mode"], "MeshTemporalRangeFromDataProvider")
        self.assertEqual(qts["start_date"], "2022-08-15T18:40:00Z")
        self.assertEqual(qts["end_date"], "2022-08-15T19:00:00Z")
















