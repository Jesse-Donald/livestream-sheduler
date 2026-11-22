import os
import secrets
from functools import wraps
from flask import Flask, render_template, redirect, request, session, url_for, render_template_string, abort
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField
from wtforms.validators import DataRequired, Length
from werkzeug.middleware.proxy_fix import ProxyFix

from getConfig import *
from shedule import *
from getThumb import *
from planningCenter import *
from googleAuth import *

app = Flask(__name__)

# Trust Nginx Proxy Manager headers (including X-Forwarded-Prefix for /stream)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

# Use a fixed secret key from env so sessions survive restarts and multi-worker setups
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or "change-me-in-production-to-a-fixed-random-string"

# Secure session cookies for HTTPS (coffee.castlehilladventist.church)
app.config.update(
    SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")
CRON_SECRET_TOKEN = os.environ.get("CRON_SECRET_TOKEN")


def get_subpath():
    return os.environ.get("URL_SUBPATH", "/").strip().strip('"').strip("'")


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get("logged_in"):
            return redirect(get_subpath() + '/login')
        return f(*args, **kwargs)
    return decorated_function


class NameForm(FlaskForm):
    title = StringField('Stream Title', validators=[DataRequired()])
    name = StringField('Preacher', validators=[DataRequired(), Length(1, 40)])
    submit = SubmitField('Update Preview')


class LoginForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired()])
    password = PasswordField('Password', validators=[DataRequired()])
    submit = SubmitField('Log In')


LOGIN_TEMPLATE = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Livestream Studio - Login</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background: #f4f5f7; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; }
    .card { background: white; padding: 2rem; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); width: 100%; max-width: 340px; }
    h2 { margin-top: 0; text-align: center; color: #1f2937; }
    .field { margin-bottom: 1rem; }
    label { display: block; margin-bottom: 0.4rem; font-weight: 500; color: #374151; }
    input[type="text"], input[type="password"] { width: 100%; padding: 0.6rem; border: 1px solid #d1d5db; border-radius: 4px; box-sizing: border-box; }
    input[type="submit"] { width: 100%; padding: 0.7rem; background: #2563eb; color: white; border: none; border-radius: 4px; font-weight: 600; cursor: pointer; }
    input[type="submit"]:hover { background: #1d4ed8; }
    .error { color: #dc2626; background: #fee2e2; padding: 0.6rem; border-radius: 4px; margin-bottom: 1rem; text-align: center; font-size: 0.9rem; }
  </style>
</head>
<body>
  <div class="card">
    <h2>Livestream Studio</h2>
    {% if error %}<div class="error">{{ error }}</div>{% endif %}
    <form method="post">
      {{ form.hidden_tag() }}
      <div class="field">
        {{ form.username.label }}
        {{ form.username() }}
      </div>
      <div class="field">
        {{ form.password.label }}
        {{ form.password() }}
      </div>
      {{ form.submit() }}
    </form>
  </div>
</body>
</html>
"""


@app.route("/login", methods=['GET', 'POST'])
def login():
    if session.get("logged_in"):
        return redirect(get_subpath())

    form = LoginForm()
    error = None

    if form.validate_on_submit():
        valid_user = secrets.compare_digest(form.username.data, ADMIN_USERNAME)
        valid_pass = bool(ADMIN_PASSWORD) and secrets.compare_digest(form.password.data, ADMIN_PASSWORD)

        if valid_user and valid_pass:
            session["logged_in"] = True
            return redirect(get_subpath())
        error = "Invalid username or password."

    return render_template_string(LOGIN_TEMPLATE, form=form, error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/", methods=['GET', 'POST'])
@login_required
def index():
    data = getConfig()
    form = NameForm()
    if form.validate_on_submit():
        writeConfig('Preacher', form.name.data)
        writeConfig('SermonTitle', form.title.data)
        generateThumb()
        return redirect(get_subpath())
    else:
        form.name.data = data['Preacher']
        form.title.data = data['SermonTitle']

    return render_template('index.html', data=data, form=form)


@app.route("/createstream")
def generatestream():
    token = request.headers.get("X-Cron-Token") or request.args.get("token")
    is_cron = bool(CRON_SECRET_TOKEN) and bool(token) and secrets.compare_digest(token, CRON_SECRET_TOKEN)

    if not (session.get("logged_in") or is_cron):
        if request.headers.get("X-Cron-Token") or request.args.get("token"):
            abort(401)
        return redirect(url_for("login"))

    createStream()
    return redirect(get_subpath())


@app.route("/generateThumb")
@login_required
def schedule():
    getNames()
    generateThumb()
    return redirect(get_subpath())


@app.route("/getauthurl")
@login_required
def authurl():
    # Clicking the button hits /getauthurl and immediately redirects to Google
    auth_url, state, code_verifier = getAuthURL()
    session["oauth_state"] = state
    session["code_verifier"] = code_verifier
    return redirect(auth_url)


@app.route("/auth_return")
@login_required
def auth_return():
    auth_creds_return(
        request,
        state=session.get("oauth_state"),
        code_verifier=session.get("code_verifier"),
    )
    # Opens the logged-in user's own YouTube Studio
    return redirect("https://studio.youtube.com")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
