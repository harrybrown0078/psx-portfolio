"""Start file for web hosts (Render: gunicorn wsgi:application). The online version always needs a login."""
from app import wsgi as application
