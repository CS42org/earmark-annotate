"""Earmark Annotate server."""
__version__ = "1.0.0"

import os

# numpy and scipy each reserve about 30 MB for every processor thread, 1.4 GB on a large computer, for sums this app
# hardly does. Two threads are as fast here. It must be set before they are imported.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
