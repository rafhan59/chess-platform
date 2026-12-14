from django.conf import settings


def ads(request):
    """AdSense settings for templates. Ads render only when a client id is set."""
    return {"ads": {
        "client_id": settings.ADSENSE_CLIENT_ID,
        "slots": settings.ADSENSE_SLOTS,
        "show_placeholders": settings.SHOW_AD_PLACEHOLDERS,
    }}
