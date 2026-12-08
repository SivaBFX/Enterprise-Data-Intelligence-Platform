"""Scoped cache invalidation registry for Gold dataset loaders.

Refresh actions clear only the app's registered data caches instead of the
process-wide ``st.cache_data`` store, so other users' warm caches survive.
"""

from typing import Any, Callable, List

_CACHED_LOADERS: List[Callable[..., Any]] = []


def register_cached_loader(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Register a ``st.cache_data``-decorated loader so Refresh can target it.

    Decorate *above* ``st.cache_data`` so the registered object is the
    cache-wrapped function (which exposes ``.clear()`` on real runtimes)::

        @register_cached_loader
        @st.cache_data(ttl=300)
        def load_dataset(...): ...
    """
    if fn not in _CACHED_LOADERS:
        _CACHED_LOADERS.append(fn)
    return fn


def clear_data_caches() -> int:
    """Clear registered loaders and return how many were cleared. Never raises.

    Loaders without a ``.clear`` (e.g. offline test stubs) are skipped safely.
    """
    cleared = 0
    for fn in list(_CACHED_LOADERS):
        clear = getattr(fn, "clear", None)
        if callable(clear):
            try:
                clear()
                cleared += 1
            except Exception:
                continue
    return cleared


def registered_loader_count() -> int:
    """Return the number of registered data loaders (for diagnostics/tests)."""
    return len(_CACHED_LOADERS)
