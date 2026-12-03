"""Feature flag checks. Fail closed: a missing flag counts as disabled."""
from functools import wraps

from django.http import Http404

from .models import FeatureFlag


def is_enabled(key):
    return FeatureFlag.objects.filter(key=key, is_enabled=True).exists()


def require_feature(key):
    """View decorator: a disabled feature answers with 404, the same as a page that does not exist."""
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not is_enabled(key):
                raise Http404
            return view(request, *args, **kwargs)
        return wrapper
    return decorator
