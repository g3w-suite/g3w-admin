from django import get_version as dj_get_version
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
from django.http import HttpResponse, Http404
from django.shortcuts import redirect
from django.utils.translation import gettext_lazy as _

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from owslib.wms import WebMapService
from weasyprint import HTML as WeasyHTML
from qgis.core import NULL, Qgis, QgsCoordinateReferenceSystem
from urllib.parse import urlparse, urlunparse, parse_qs, urlencode

from drf_spectacular.utils import (
    extend_schema,
    OpenApiParameter,
    OpenApiExample,
    OpenApiResponse,
    inline_serializer,
)
from rest_framework import serializers as _drf_serializers

from base.version import get_version
from core.api.authentication import CsrfExemptSessionAuthentication
from core.api.permissions import ProjectPermission
from core.api.base.views import G3WAPIView, APIException
from core.models import ShortURL, PermaLinkURL
from core.utils.geo import get_crs_bbox, get_crs_epsg, get_crs_proj4
from core.utils.qgisapi import (
    expression_eval,
    ExpressionEvalError,
    ExpressionFormDataError,
    ExpressionParseError,
    ExpressionLayerError
)

import json, platform, logging

logger = logging.getLogger(__name__)


class APIExpressionEvalError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = _('Expression evaluation error.')
    default_code = 'expression_eval_error'

class APIExpressionParseError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = _('Expression parse error.')
    default_code = 'expression_parse_error'


class APIExpressionEmptyError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = _('Expression empty error.')
    default_code = 'expression_empty_error'


class APIExpressionFormDataError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = _('Expression form data error.')
    default_code = 'expression_form_data_error'


class APIExpressionLayerError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = _('Layer error.')
    default_code = 'expression_layer_error'


LAYERVECTORVIEW_CLASS_DEFAULT = 'LayerVectorView'
LAYERVECTORVIEW_CLASSES = dict()
LAYERRASTERVIEW_CLASS_DEFAULT = 'LayerRasterView'
LAYERRASTERVIEW_CLASSES = dict()
USERMEDIAHANDLER_CLASSES = dict()

for app_name in settings.G3WADMIN_PROJECT_APPS:
    projectAppModule = __import__('{}.vector'.format(app_name))
    LAYERVECTORVIEW_CLASSES[app_name] = getattr(projectAppModule.vector, LAYERVECTORVIEW_CLASS_DEFAULT)
    USERMEDIAHANDLER_CLASSES[app_name] = getattr(projectAppModule.vector, 'UserMediaHandler')

    # For raster
    projectAppModule = __import__('{}.raster'.format(app_name))
    LAYERRASTERVIEW_CLASSES[app_name] = getattr(projectAppModule.raster, LAYERRASTERVIEW_CLASS_DEFAULT)


@csrf_exempt  # put exempt here because as_view method is outside url bootstrap declaration
def layer_vector_view(request, project_type, project_id, layer_name, *args, **kwargs):
    """Api vector view"""

    # instance module vector view
    view = LAYERVECTORVIEW_CLASSES[project_type].as_view()
    kwargs.update({'project_type': project_type,
                   'project_id': project_id, 'layer_name': layer_name})
    return view(request, *args, **kwargs)


@csrf_exempt  # put exempt here because as_view method is outside url bootstrap declaration
def layer_raster_view(request, project_type, project_id, layer_name, *args, **kwargs):
    """Api raster view"""

    # instance module vector view
    view = LAYERRASTERVIEW_CLASSES[project_type].as_view()
    kwargs.update({'project_type': project_type,
                   'project_id': project_id, 'layer_name': layer_name})
    return view(request, *args, **kwargs)


@extend_schema(
    summary='Deploy information',
    description='Returns the G3W-SUITE version, the list of installed optional '
                'modules and the runtime environment (Python, Django, QGIS Server).',
    responses=inline_serializer(
        name='DeployInfoData',
        fields={
            'version': _drf_serializers.CharField(),
            'modules': _drf_serializers.ListField(child=_drf_serializers.CharField()),
            'environment': inline_serializer(
                name='DeployInfoEnvironment',
                fields={
                    'python_version': _drf_serializers.CharField(),
                    'django_version': _drf_serializers.CharField(),
                    'qgis-server-version': _drf_serializers.CharField(),
                },
            ),
        },
    ),
)
class G3WSUITEInfoAPIView(G3WAPIView):
    """
    General informations about deploy.
    Version, module installed etc..
    """

    def get(self, request, **kwargs):

        # add g3w-suite version
        res = {
            'data': {
                'version': get_version(),
                'modules': settings.G3WADMIN_LOCAL_MORE_APPS,
                'environment': {
                    'python_version': get_version(platform.sys.version_info),
                    'django_version': dj_get_version(),
                    'qgis-server-version': Qgis.QGIS_VERSION

                }
            }

        }

        self.results.results.update(res)

        return Response(self.results.results)


@extend_schema(
    summary='Evaluate a QGIS expression',
    description='Evaluate a `QgsExpression` in the context of a project and an '
                'optional layer/feature form.',
    parameters=[
        OpenApiParameter(name='project_id', type=int, location=OpenApiParameter.PATH,
                         description='Numeric ID of the QGIS project (qdjango).'),
    ],
    request=inline_serializer(
        name='ExpressionEvalRequest',
        fields={
            'expression': _drf_serializers.CharField(help_text='QgsExpression text.'),
            'qgs_layer_id': _drf_serializers.CharField(required=False),
            'form_data': _drf_serializers.JSONField(required=False, help_text='GeoJSON feature.'),
            'formatter': _drf_serializers.IntegerField(required=False, default=0),
            'parent': _drf_serializers.CharField(required=False, allow_null=True),
            'field_name': _drf_serializers.CharField(required=False, allow_null=True),
        },
    ),
    responses=inline_serializer(
        name='ExpressionEvalData',
        fields={'value': _drf_serializers.JSONField()},
    ),
)
class QgsExpressionLayerContextEvalView(G3WAPIView):
    """This POST only API accepts a QgsExpression, a qdjango project_id and optionally a
        QGIS layer id and a GeoJSON feature data and returns the evaluated QgsExpression
        in the feature form context.

    Mandatory payload:

    `qexpression`: text of the QgsExpression to be evaluated,

    Optional JSON payload:

    `form_data`: GeoJSON representation of the feature currently being edited.
    `qgs_layer_id`: QGIS layer id

    """

    permission_classes = (ProjectPermission,)

    authentication_classes = (
        CsrfExemptSessionAuthentication,
    )

    def post(self, request, project_id, format=None):
        """
        This method accepts a QgsExpression a qdjango project_id and  QGIS layer ID and an optional geojson
        feature data and returns the evaluated QgsExpression in the feature form context.
        """

        if request.content_type != 'application/json':
            try:
                data = json.loads(request.data.get('_content'))
                expression_text = data.get('expression')
                form_data = data.get('form_data')
                qgs_layer_id = data.get('qgs_layer_id')
                formatter = data.get('formatter', '0')
                parent = data.get('parent', None)
                field_name = data.get('field_name', None)
            except:
                raise APIExpressionEmptyError()
        else:
            expression_text = request.data.get('expression')
            form_data = request.data.get('form_data')
            qgs_layer_id = request.data.get('qgs_layer_id')
            formatter = request.data.get('formatter', '0')
            parent = request.data.get('parent', None)
            field_name = request.data.get('field_name', None)

        if expression_text is None:
            raise APIExpressionEmptyError()

        try:
            result = expression_eval(
                expression_text, project_id, qgs_layer_id, form_data, int(formatter), parent, field_name)

            # Case Qvariant NULL
            if result == NULL:
                result = ''

        except ExpressionFormDataError as ex:
            raise APIExpressionFormDataError(str(ex))
        except ExpressionEvalError as ex:
            raise APIExpressionEvalError(str(ex))
        except ExpressionParseError as ex:
            raise APIExpressionParseError(str(ex))
        except ExpressionLayerError as ex:
            raise APIExpressionLayerError(str(ex))

        self.results.results.update({'value': result})
        return Response(self.results.results)


class InterfaceOws(G3WAPIView):
    """
    API interface view for client. Retrieve information about ows (i.e. wms) service
    Only POST request are available on this view.
    """

    _service_available = {
        'wms': WebMapService
    }

    authentication_classes = (
        CsrfExemptSessionAuthentication,
    )

    def post(self, request, **kwargs):

        # Check for content type accept only 'application/json'

        if request.content_type != 'application/json':
            return APIException("Interface OWS accept only 'application/json request'")

        post_data = json.loads(request.body)

        # Required
        url = post_data.get('url')
        if not url:
            raise APIException("'url' parameter must be provided.")

        service = post_data.get('service')
        if not service:
            raise APIException("'service' parameter must be provided.")
        service = service.lower()

        if service not in self._service_available.keys():
            raise APIException(f"Service '{service}' is not available.")

        # Not required:
        version = post_data.get('version', '1.3.0')

        ows = self._service_available[service](url, version=version)

        # Identification
        # -----------------------------------
        self.results.results.update({'title': ows.identification.title, 'abstract': ows.identification.abstract})

        # Add methods
        methods = {}

        for method in ('GetMap', 'GetFeatureInfo', 'GetCapabilities'):


            if method == 'GetMap':

                if method not in methods:
                    methods[method] = {}

                # GetMap
                # -----------------------------------
                methods[method].update({'formats': ows.getOperationByName('GetMap').formatOptions})

                # Add methods
                try:
                    methods[method].update(
                        {"urls": ows.getOperationByName("GetMap").methods}
                    )
                except Exception as e:

                    # Case where OWS service doesn't support GetMap
                    logger.debug(f'The service {url} doesn\'t support GetMap, err: {str(e)}')


            if method == 'GetFeatureInfo':

                # GetFeatureInfo
                # -----------------------------------
                try:
                    if method not in methods:
                        methods[method] = {}
                    methods[method].update({'formats': ows.getOperationByName('GetFeatureInfo').formatOptions})
                    methods[method].update({"methods": ows.getOperationByName("GetFeatureInfo").methods})
                except Exception as e:

                    # Case where OWS service doesn't support GetFeatureInfo
                    logger.debug(f'The service {url} doesn\'t support GetFeatureInfo, err: {str(e)}')

            if method == 'GetCapabilities':

                # GetCapabilities
                # -----------------------------------
                try:
                    if method not in methods:
                        methods[method] = {}
                    methods[method].update({'formats': ows.getOperationByName('GetCapabilities').formatOptions})
                    methods[method].update({"methods": ows.getOperationByName("GetCapabilities").methods})
                except Exception as e:

                    # Case where OWS service doesn't support GetCapabilities
                    logger.debug(f'The service {url} doesn\'t support GetCapabilities, err: {str(e)}')

        self.results.results.update({'methods': methods})

        # Layers
        # -----------------------------------
        available_layers = list(ows.contents)

        # add styles for every layer
        layers = []
        for al in available_layers:

            # Build crs
            crss = []
            for srid in ows[al].crsOptions:
                crs = QgsCoordinateReferenceSystem(srid)
                if not crs.isValid():
                    crs = QgsCoordinateReferenceSystem()
                    if not crs.createFromOgcWmsCrs(srid):
                        crs = QgsCoordinateReferenceSystem(f"EPSG:{srid}")

                proj4 = get_crs_proj4(crs)

                crss.append({
                    'authid': crs.authid(),
                    'epsg': get_crs_epsg(crs),
                    'proj4': proj4,
                    'geographic': crs.isGeographic(),
                    'axisinverted': crs.hasAxisInverted(),
                    'extent': get_crs_bbox(crs)

                })


            layers.append({
                'name': al,
                'title': ows[al].title,
                'abstract': ows[al].abstract,
                'crss': crss,
                'styles': ows[al].styles,
                'parent': ows[al].parent.id if ows[al].parent else None
            })

        self.results.results.update({'layers': layers})

        return Response(self.results.results)


@extend_schema(
    summary='CRS information by EPSG code',
    parameters=[
        OpenApiParameter(name='epsg', type=int, location=OpenApiParameter.PATH,
                         description='EPSG numeric code (e.g. 4326).'),
    ],
    responses=inline_serializer(
        name='CRSInfoData',
        fields={
            'epsg': _drf_serializers.IntegerField(),
            'proj4': _drf_serializers.CharField(),
            'geographic': _drf_serializers.BooleanField(),
            'axisinverted': _drf_serializers.BooleanField(),
            'extent': _drf_serializers.ListField(child=_drf_serializers.FloatField()),
        },
    ),
)
class CRSInfoAPIView(G3WAPIView):
    """
    API REST service for info about CRS ask by ESPG code
    """

    def get(self, request, **kwargs):

        authid = request.query_params.get('authid')
        if authid:
            crs = QgsCoordinateReferenceSystem(authid)
            if not crs.isValid():
                crs = QgsCoordinateReferenceSystem()
                crs.createFromOgcWmsCrs(authid)
        elif 'epsg' in kwargs:
            authid = f"EPSG:{kwargs['epsg']}"
            crs = QgsCoordinateReferenceSystem(authid)
        else:
            raise ValidationError({'authid': 'A CRS authid is required.'})

        if not crs.isValid():
            raise ValidationError({'authid': f"CRS '{authid}' is not valid or available in QGIS."})

        proj4 = get_crs_proj4(crs)
        extent = get_crs_bbox(crs)

        self.results.results.update({
            'data': {
                'authid': crs.authid(),
                'epsg': get_crs_epsg(crs),
                'proj4': proj4,
                'geographic': crs.isGeographic(),
                'axisinverted': crs.hasAxisInverted(),
                'extent': extent
            }
        })

        return Response(self.results.results)


@extend_schema(
    summary='Render HTML to PDF',
    description='Renders the provided HTML markup to a PDF document via WeasyPrint and '
                'streams it back as an attachment.',
    request=inline_serializer(
        name='Html2PdfRequest',
        fields={
            'html': _drf_serializers.CharField(help_text='Full HTML markup to render.'),
            'filename': _drf_serializers.CharField(required=False, default='download.pdf'),
        },
    ),
    responses={200: OpenApiResponse(
        description='PDF binary stream (`Content-Type: application/pdf`).',
    )},
)
class HTML2PDFAPIView(G3WAPIView):
    """
    API REST service for HTML to PDF conversion
    """

    authentication_classes = (
        CsrfExemptSessionAuthentication,
    )

    def post(self, request, **kwargs):

        if 'html' not in request.data:
            raise APIException('`html` parameter must be provided.')

        pdf = WeasyHTML(string=request.data['html'])
        pdf_document = pdf.render()

        filename = request.data.get('filename', 'download.pdf')
        response = HttpResponse(pdf_document.write_pdf(), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename={filename}'

        return response

@extend_schema(
    summary='Create a short URL',
    request=inline_serializer(
        name='ShortURLRequest',
        fields={'url': _drf_serializers.URLField()},
    ),
    responses=inline_serializer(
        name='ShortURLData',
        fields={'short_url': _drf_serializers.CharField()},
    ),
)
class ShortURLView(G3WAPIView):
    """ API view to get a short url code """

    authentication_classes = (
        CsrfExemptSessionAuthentication,
    )

    def post(self, request, **kwargs):

        obj, created = ShortURL.objects.get_or_create(original_url=request.data['url'])

        self.results.results.update({
            'data': {
                'short_url': obj.get_short_url(),
            }
        })

        return Response(self.results.results)

    @staticmethod
    def redirect_url(request, code):
        """ Simple view for shorturl redirect"""
        try:
            obj = ShortURL.objects.get(short_code=code)
            return redirect(obj.original_url)
        except ShortURL.DoesNotExist:
            raise Http404("Short link not found")


@extend_schema(
    summary='Create a permalink code',
    description='Stores arbitrary JSON state and returns a short permalink code.',
    request=_drf_serializers.JSONField,
    responses=inline_serializer(
        name='PermaLinkData',
        fields={'permalink_code': _drf_serializers.CharField()},
    ),
)
class PermaLinkView(G3WAPIView):
    """ API view to get a short url code for a permalink """

    authentication_classes = (
        CsrfExemptSessionAuthentication,
    )

    def post(self, request, **kwargs):
        """
        Permalink creation
        """
        obj, created = PermaLinkURL.objects.update_or_create(data=request.data)
        self.results.results.update({
            'data': {
                'permalink_code': obj.permalink_code
            }
        })
        return Response(self.results.results)


class PermaLinkRedirectView(G3WAPIView):
    @extend_schema(
        summary='Redirect using a permalink code',
        responses={
            302: OpenApiResponse(description='Redirect to the permalink target'),
            404: OpenApiResponse(description='Permalink not found'),
        },
    )
    def get(self, request, code, **kwargs):
        try:
            obj = PermaLinkURL.objects.get(permalink_code=code)
            url = urlparse(obj.data['url'])
            qs = parse_qs(url.query)
            # Set the permalink_code parameter
            qs['permalink_code'] = code
            return redirect(urlunparse(url._replace(query=urlencode(qs, doseq=True))))
        except PermaLinkURL.DoesNotExist:
            raise Http404("Permalink not found")
