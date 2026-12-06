"""Translate between the kernel snapshot view and the unchanged zoo record shape."""

CORE_FIELDS = frozenset({
    'tile', 'pos', 'path', 'pathStartedAt', 'speed', 'facing', 'worldVersion',
})


def kernel_snapshot(snapshot):
    view = {}
    for key, record in snapshot.items():
        core, ext = {}, {}
        for name, value in record.items():
            (core if name in CORE_FIELDS else ext)[name] = value
        view[key] = {**core, 'ext': ext}
    return view


def zoo_snapshot(view, target):
    # Retain the top-level object shared with the workshop during a tick.
    target.clear()
    target.update({key: {**{k: v for k, v in record.items() if k != 'ext'}, **record['ext']}
                   for key, record in view.items()})
    return target
