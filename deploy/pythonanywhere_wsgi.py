# PythonAnywhere WSGI file for Goalie Forecast Lab.
#
# Copy ALL of this into the WSGI file PythonAnywhere gives you (Web tab -> "WSGI configuration file"),
# replacing everything that's there. Then change the two lines marked CHANGE ME.
import os
import sys

USERNAME = "yourusername"                       # CHANGE ME: your PythonAnywhere username
PROJECT = f"/home/{USERNAME}/goalie_platform"

if PROJECT not in sys.path:
    sys.path.insert(0, PROJECT)

os.environ["DJANGO_SETTINGS_MODULE"] = "goalieproj.settings"
os.environ["DJANGO_ALLOWED_HOSTS"] = f"{USERNAME}.pythonanywhere.com"
os.environ["DJANGO_SECRET_KEY"] = "paste-a-long-random-key-here"   # CHANGE ME (see the guide, step 5)

from django.core.wsgi import get_wsgi_application  # noqa: E402

application = get_wsgi_application()
