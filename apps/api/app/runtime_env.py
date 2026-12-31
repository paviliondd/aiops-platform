"""Where credentials are looked up: what an administrator entered in the interface first, then the environment of the pod.

The overlay is kept apart from os.environ on purpose. Programs that this service starts inherit os.environ, never these values.
"""
import os
from collections.abc import Mapping


class Environment(Mapping):
    def __init__(self): self.overlay = {}
    def __getitem__(self, name):
        overlay = self.overlay
        return overlay[name] if name in overlay else os.environ[name]
    def __iter__(self): return iter({**os.environ, **self.overlay})
    def __len__(self): return len({**os.environ, **self.overlay})
    def __repr__(self): return "<Environment>"


ENV = Environment()
