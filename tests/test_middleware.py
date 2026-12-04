import io

from django.core.exceptions import RequestDataTooBig
from django.core.handlers.wsgi import WSGIRequest
from django.test import SimpleTestCase, override_settings

from nhcx.middleware import ChunkedTransferEncodingMiddleware

NHCX_CALLBACK = "/api/nhcx/v1/insuranceplan/on_request"


def chunked_request(path: str, body: bytes) -> WSGIRequest:
    return WSGIRequest(
        {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": path,
            "SERVER_NAME": "testserver",
            "SERVER_PORT": "80",
            "HTTP_TRANSFER_ENCODING": "chunked",
            "wsgi.input": io.BytesIO(body),
            "wsgi.input_terminated": True,
        }
    )


@override_settings(
    DATA_UPLOAD_MAX_MEMORY_SIZE=10,
    PLUGIN_CONFIGS={"nhcx": {"NHCX_MAX_BODY_BYTES": 100}},
)
class ChunkedBodyLimitTests(SimpleTestCase):
    def setUp(self):
        self.middleware = ChunkedTransferEncodingMiddleware(lambda request: request)

    def test_nhcx_route_accepts_body_above_django_limit(self):
        body = b"x" * 100
        request = self.middleware(chunked_request(NHCX_CALLBACK, body))
        self.assertEqual(request.read(), body)
        self.assertEqual(request.body, body)

    def test_nhcx_route_rejects_body_above_plugin_limit(self):
        with self.assertRaises(RequestDataTooBig):
            self.middleware(chunked_request(NHCX_CALLBACK, b"x" * 101))

    def test_other_routes_keep_django_limit(self):
        with self.assertRaises(RequestDataTooBig):
            self.middleware(chunked_request("/api/v1/users/", b"x" * 11))
