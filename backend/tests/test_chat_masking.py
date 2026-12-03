"""Chat masking: phone and account numbers and requests to pay outside Runns are hidden,
prices and quantities are not."""

from __future__ import annotations

import pytest

from app.chat.masking import MASK, mask


@pytest.mark.parametrize(
    "text",
    [
        "call me on 08031234567",
        "my number is 0803 123 4567",
        "0803-123-4567 is my line",
        "+234 803 123 4567",
        "2348031234567",
        "07012345678 abeg",
        "send it to 0123456789 GTB",
        "account 0123 456 789 0",
        "transfer to my account please",
        "send the money to my opay",
        "just pay me directly",
        "what is your account number?",
    ],
)
def test_contact_and_payment_details_are_hidden(text: str) -> None:
    result = mask(text)
    assert result.masked
    assert MASK in result.text


@pytest.mark.parametrize(
    "text",
    [
        "Crayfish is ₦2,900 now",
        "tomatoes 2000",
        "I bought 2 mudu for 2900",
        "Order RN-2046 is on the way",
        "give me 3 paint of garri",
        "the price went up by 300 naira",
        "I'll pay when it arrives",
        "Perfect, thank you. Please make the pepper the hot type.",
        "12:30 at the blue gate",
    ],
)
def test_prices_quantities_and_ordinary_chat_are_left_alone(text: str) -> None:
    result = mask(text)
    assert not result.masked
    assert result.text == text
