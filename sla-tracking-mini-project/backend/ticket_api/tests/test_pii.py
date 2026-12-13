from ticket_api.pii import mask_pii


def test_masks_email_addresses() -> None:
    text = "Contact ayusha@example.com for the account details."

    assert mask_pii(text) == "Contact [EMAIL] for the account details."


def test_masks_indian_mobile_numbers() -> None:
    assert mask_pii("Call 9876543210.") == "Call [PHONE]."
    assert mask_pii("Call +91 9876543210.") == "Call [PHONE]."
    assert mask_pii("Call 98765 43210.") == "Call [PHONE]."
    assert mask_pii("Call +91-9876543210.") == "Call [PHONE]."
    assert mask_pii("Call 09876543210.") == "Call [PHONE]."


def test_masks_international_phone_numbers() -> None:
    assert mask_pii("Call +1 415 555 2671.") == "Call [PHONE]."
    assert mask_pii("Call +44 20 7946 0958.") == "Call [PHONE]."
    assert mask_pii("Call +1 (415) 555-2671.") == "Call [PHONE]."


def test_masks_multiple_pii_values_in_one_description() -> None:
    text = (
        "Email ayusha@example.com, call 9876543210, "
        "or reach the vendor at +1 415 555 2671."
    )

    masked = mask_pii(text)

    assert masked == (
        "Email [EMAIL], call [PHONE], or reach the vendor at [PHONE]."
    )
    assert "ayusha@example.com" not in masked
    assert "9876543210" not in masked
    assert "415 555 2671" not in masked


def test_text_without_pii_is_unchanged() -> None:
    text = "The laptop will not boot after the latest update."

    assert mask_pii(text) == text


def test_empty_text_is_unchanged() -> None:
    assert mask_pii("") == ""
