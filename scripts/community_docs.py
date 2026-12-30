"""Publish only the pages listed in the documentation menu, with their images and styles."""

from pathlib import Path

from mkdocs.structure.files import Files


def _nav_paths(entries):
    for entry in entries:
        value = next(iter(entry.values()))
        if isinstance(value, list):
            yield from _nav_paths(value)
        else:
            yield value


def on_files(files, *, config):
    public_paths = set(_nav_paths(config.nav))
    docs_dir = Path(config.docs_dir)
    return Files(
        file
        for file in files
        if file.src_dir is None
        or Path(file.src_dir) != docs_dir
        or file.src_uri in public_paths
        or file.src_uri.startswith(("images/", "assets/"))
    )
