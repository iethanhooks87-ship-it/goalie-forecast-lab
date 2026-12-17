# Putting the site online with PythonAnywhere (free)

About 20 minutes the first time. Your site will live at `https://YOURUSERNAME.pythonanywhere.com`.

**How it works:** PythonAnywhere runs the *website*. The *model* (downloading data and refitting) keeps
running on your own computer. Each week you upload one updated file, the database.

Wherever you see `YOURUSERNAME` below, type your PythonAnywhere username instead.

---

## Part 1: On your own computer

**1. Make sure the model is up to date.** In the project folder:

```bash
python manage.py fetch_data --refresh-current
```

```bash
python manage.py fit_model
```

(On a Mac, type `python3` instead of `python`; on Windows, `py`.) Wait for `done`. If it prints
a red **WARNING**, run `fit_model` again before publishing.

**2. Build the upload file:**

```bash
python deploy/make_pythonanywhere_zip.py
```

This makes `goalie_site_upload.zip` (about 1–2 MB) in the project folder: the website plus the database.
It leaves out the raw downloads and model files, which the website doesn't need.

---

## Part 2: On PythonAnywhere

**3. Make an account** at [pythonanywhere.com](https://www.pythonanywhere.com) and pick the free
**Beginner** plan. Your username becomes part of your web address, so pick a professional one
(for example `ethanhooks`).

**4. Upload and unpack the project.**
- Open the **Files** tab, click **Upload a file**, and choose `goalie_site_upload.zip`.
- Open the **Consoles** tab and click **Bash**. A black terminal window opens. Type:

```bash
unzip goalie_site_upload.zip
```

You should now have a folder called `goalie_platform`.

**5. Install the website's packages.** In the same Bash console:

```bash
mkvirtualenv --python=/usr/bin/python3.13 goalies
```

```bash
pip install -r goalie_platform/requirements-web.txt
```

```bash
cd goalie_platform && python manage.py collectstatic --noinput && python manage.py check
```

The last line should end with `System check identified no issues`.
(If `python3.13` isn't found, use `python3.12` in the first command and in step 6.)

Then make a secret key (a long random password the site uses internally) and **copy what it prints**:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

**6. Create the web app.** Open the **Web** tab:
- Click **Add a new web app** and then **Next** (keeps the free address).
- Choose **Manual configuration**. Don't pick the "Django" option: it would create a new, empty project.
- Choose **Python 3.13** (or the version you used in step 5), then **Next**.

**7. Fill in the Web tab** (scroll down to each section):

| Section | What to enter |
|---|---|
| **Code → Source code** | `/home/YOURUSERNAME/goalie_platform` |
| **Virtualenv** | `/home/YOURUSERNAME/.virtualenvs/goalies` |
| **Static files** | URL: `/static/` · Directory: `/home/YOURUSERNAME/goalie_platform/staticfiles` |
| **Security → Force HTTPS** | turn it **on** |

**8. Edit the WSGI file** (the file that tells PythonAnywhere how to start the site).
- In the **Code** section, click the link next to **WSGI configuration file**.
- Delete everything in it.
- Open `deploy/pythonanywhere_wsgi.py` from the project on your computer, copy all of it, and paste it in.
- Change the two lines marked `CHANGE ME`:
  - `USERNAME = "yourusername"` → your username, keeping the quotes
  - `"paste-a-long-random-key-here"` → the secret key from step 5, keeping the quotes
- Click **Save**.

**9. Go live.** Back on the **Web** tab, click the big green **Reload** button, then open
`https://YOURUSERNAME.pythonanywhere.com`. 🎉

---

## Weekly update (during the season)

1. On your computer, run step 1 (`fetch_data --refresh-current`, then `fit_model`).
2. On PythonAnywhere's **Files** tab, open the `goalie_platform` folder, click **Upload a file**, and
   choose your new `db.sqlite3`. It replaces the old one.
3. **Web** tab → **Reload**.

## When you change the code (not just the data)

1. On your computer, run step 2 to rebuild `goalie_site_upload.zip`, and upload it on the **Files** tab.
2. In a **Bash** console:

```bash
unzip -o goalie_site_upload.zip
```

```bash
workon goalies && cd goalie_platform && pip install -r requirements-web.txt && python manage.py collectstatic --noinput
```

3. **Web** tab → **Reload**.

---

## Good to know

- **Keep it switched on:** if the Web tab shows a date when the site "will be disabled," click the
  button next to it to extend it. Put a reminder in your calendar.
- **If the site shows "Something went wrong":** on the Web tab, open the **Error log** link and read
  the last lines. The usual causes are a typo in the username in the WSGI file, or a wrong
  folder path in step 7.
- **"Bad Request (400)":** the username in the WSGI file doesn't match your web address.
- **The admin page is off** on the live site on purpose. Use it on your own computer with `DJANGO_DEBUG=1`.
- **Data permissions:** before you share the link publicly, confirm that MoneyPuck, Hockey Reference and
  Evolving Hockey allow a public site.
