"""Langflow extension: an `OpenDocKit` component in Langflow's palette.

    pip install opendockit        # into the environment Langflow runs in (Langflow 1.13 or later)

Langflow finds the extension by itself when it starts: the `langflow.extensions` entry point names this package, and its
`extension.json` points Langflow at the bundle folder (`components/opendockit`). Langflow imports the component module by
its file, so this package imports nothing.
"""
