# Build step: puts Python, its standard library and the packages into the app the way iOS wants them (every binary module a signed framework).
set -e
: "${EXPANDED_CODE_SIGN_IDENTITY:=-}"          # an unsigned simulator build has no identity: sign for this Mac only
X=libraries/Python.xcframework
. "$PROJECT_DIR/$X/build/utils.sh"
# frameworks of an earlier build: modules that are no longer in the app would stay in it
[ ! -d "$CODESIGNING_FOLDER_PATH/Frameworks" ] || find "$CODESIGNING_FOLDER_PATH/Frameworks" -mindepth 1 -maxdepth 1 ! -name "Python.framework" -exec rm -rf {} +
install_stdlib $X
LIB=$(echo "$CODESIGNING_FOLDER_PATH"/python/lib/python3.*)
(cd "$LIB" && rm -rf test idlelib tkinter turtledemo turtle.py ensurepip venv pydoc_data lib2to3 config-3* lib-dynload/_test* lib-dynload/_ctypes_test* lib-dynload/xx*
    # modules the app never uses
    rm -rf unittest pydoc.py _pyrepl curses dbm wsgiref xmlrpc sqlite3 mailbox.py lib-dynload/_sqlite3* lib-dynload/_zstd* lib-dynload/_curses* lib-dynload/_dbm*)
rsync -a --delete "$PROJECT_DIR/libraries/packages-$PLATFORM_NAME/" "$CODESIGNING_FOLDER_PATH/app_packages/"
(cd "$CODESIGNING_FOLDER_PATH/app_packages" && find . \( -name "*.pyi" -o -name "*.a" -o -name "*.h" -o -name "*.pxd" -o -name "*.c" \) -delete)          # only needed to build other software
process_dylibs $X "python/lib/$(basename "$LIB")/lib-dynload"
process_dylibs $X app_packages
find "$CODESIGNING_FOLDER_PATH" -name __pycache__ -prune -exec rm -rf {} +
