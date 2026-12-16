from django.conf import settings


def ads(request):
    """AdSense settings for templates. Ads render only when a client id is set."""
    return {"ads": {
        "client_id": settings.ADSENSE_CLIENT_ID,
        "slots": settings.ADSENSE_SLOTS,
        "show_placeholders": settings.SHOW_AD_PLACEHOLDERS,
    }}


def languages(request):
    """Languages for the header menu: code, native name and flag file, in settings order."""
    return {"language_menu": [
        {"code": code, "name": name, "flag": settings.LANGUAGE_FLAGS.get(code, "")}
        for code, name in settings.LANGUAGES
    ]}
