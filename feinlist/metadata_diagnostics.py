"""Local exception locations without exception text, locals, URLs or credentials."""
import logging
from pathlib import Path
import traceback
from uuid import uuid4


def unexpected_failure(error):
    reference=uuid4().hex[:12]
    locations=[f"{Path(frame.f_code.co_filename).name}:{line}:{frame.f_code.co_name}" for frame,line in traceback.walk_tb(error.__traceback__)]
    logging.getLogger(__name__).error("Metadata diagnostic %s: %s; %s",reference,type(error).__name__," <- ".join(locations[-8:]))
    return f"An unexpected application error stopped the search. Saved results were kept. Diagnostic reference: {reference}. See logs/feinlist.log."
