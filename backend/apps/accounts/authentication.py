from rest_framework import authentication


class SessionAuthentication(authentication.SessionAuthentication):
    """Session authentication that makes DRF answer 401 (not 403) when unauthenticated.

    DRF only returns 401 if the first authenticator supplies a WWW-Authenticate
    challenge. Distinguishing "not logged in" (401) from "logged in but not
    allowed" (403) lets the frontend redirect to the login page correctly.
    """

    def authenticate_header(self, request):
        return 'Session realm="shoestring-oee"'
