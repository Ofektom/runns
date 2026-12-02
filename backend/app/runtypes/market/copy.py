"""Customer-facing words for the market run (wireframes customer-start, -list, -choose)."""

from __future__ import annotations

from app.runtypes.base import CopyPack

COPY = CopyPack(
    name="Market run",
    description="Fresh food and groceries from Itam or Akpan Andem",
    vehicles={
        "bicycle": "Bicycle",
        "walker_motorbike": "Walker + motorbike",
        "motorbike": "Motorbike",
    },
    web={
        "list_title": "What should we buy at {market}?",
        "list_help": "Add items one by one, or paste the list you'd send a friend.",
        "vehicle.bicycle": "One agent shops and rides it to you",
        "vehicle.walker_motorbike": "Agent shops on foot, a rider delivers. Faster for longer trips",
        "vehicle.motorbike": "For heavy lists or long distances",
        "hidden_distance": "{vehicle} isn't offered for {km} km.",
        "hidden_weight": "{vehicle} isn't offered for a list this heavy.",
        "options_note": "Options depend on distance and how heavy the list is.",
        "unpriced_help": "Not in our price list yet. Set the most you want to spend.",
        "min_basket": "Your food budget must be at least {minimum}.",
    },
    whatsapp={
        "ask_pin": "Got your list. Please send your location pin: tap 📎 then Location.",
        "ask_list": "Got your location. Now send your list: type it, or send a voice note in English.",
        "unpriced_line": "not priced: {name}. Reply '{name} 2000' to set the most to spend",
        "market_picked": "We'll shop at {market}.",
    },
)
