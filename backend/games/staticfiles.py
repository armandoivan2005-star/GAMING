import os
import posixpath

from django.conf import settings
from django.contrib.staticfiles.finders import BaseFinder
from django.contrib.staticfiles.utils import matches_patterns
from django.core.files.storage import FileSystemStorage

from .catalog_assets import bundled_file


class OriginalPortalFinder(BaseFinder):
    # Share the original presentation files without serving the project root.
    files = ("styles.css", "script.js", "favicon.ico", "assets/Gaming-NovaSoft-logo.svg")

    def __init__(self, *args, **kwargs):
        self.root = settings.BASE_DIR.parent
        self.storage = FileSystemStorage(location=self.root)
        self.storage.prefix = "portal"
        super().__init__(*args, **kwargs)

    def find(self, path, find_all=False, **kwargs):
        path = path.replace(os.sep, "/")
        name = path.partition("/")[2]
        if name in self.files and path == f"portal/{name}":
            original = bundled_file(self.root, name)
            if original:
                return [str(original)] if find_all else str(original)
        return []

    def list(self, ignore_patterns):
        for name in self.files:
            if not matches_patterns(posixpath.basename(name), ignore_patterns) and bundled_file(self.root, name):
                yield name, self.storage
