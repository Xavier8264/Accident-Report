wheelhouse/ -- vendored Python wheels for the OFFLINE / air-gapped install
=========================================================================

setup.ps1 -Offline installs the dependencies from this folder with:
    pip install --no-index --find-links wheelhouse -r requirements.txt

so the target PC needs NO internet and NO admin.

HOW TO POPULATE IT
------------------
Run this ONCE on a connected machine whose Python MINOR version matches the
target PC (e.g. both 3.14). The compiled wheels (markupsafe, charset-normalizer)
are tagged cp3XX and must match, or setup.ps1's ABI guard will stop you:

    py -3 -m pip download -r requirements.txt -d wheelhouse

Then copy the whole repo (with this populated wheelhouse) to the offline PC and:

    powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Offline

WHY THE .whl FILES ARE NOT IN GIT
---------------------------------
The wheels are platform- and Python-version-specific binaries; committing them
bloats the repo and only helps one Python version. So .gitignore excludes
wheelhouse/*.whl. Vendor them per the command above for each air-gapped rollout.
(If you want a fully self-contained USB installer, just copy the folder with the
wheels present -- git is not involved at that point.)
