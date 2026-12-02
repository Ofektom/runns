from __future__ import annotations

from app.runtypes.base import CopyPack

COPY = CopyPack(
    name="Send a package",
    description="Pick up and drop off across Uyo",
    vehicles={"bicycle": "Bicycle", "motorbike": "Motorbike"},
    web={"pickup": "Where do we pick it up?", "dropoff": "Where does it go?"},
    whatsapp={"not_on_whatsapp": "Sending a package works on the Runns website for now."},
)
