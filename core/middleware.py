from django.http import HttpResponseForbidden

from .permissions import usuario_administrador


class AdminPerfilMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            request.path.startswith('/admin/')
            and request.user.is_authenticated
            and not usuario_administrador(request.user)
        ):
            return HttpResponseForbidden()
        return self.get_response(request)
