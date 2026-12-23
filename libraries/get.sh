#!/bin/sh
# Downloads the ready-made libraries the app is built with (about 60 MB, once): Python for iOS (BeeWare), NumPy for iOS (the
# project's own build) and Requests. Every file is checked against a fixed fingerprint. The router is already here.
set -e
cd "$(dirname "$0")"
PY=https://files.pythonhosted.org/packages
get() {          # url, sha256 -> tmp/<name>
    f="tmp/$(basename "$1")"
    [ -f "$f" ] || curl -fL --retry 3 --progress-bar "$1" -o "$f"
    echo "$2  $f" | shasum -a 256 -c - >/dev/null || { echo "Damaged download, removed: $f"; rm -f "$f"; exit 1; }
}
[ -f complete ] && exit 0
mkdir -p tmp; rm -rf Python.xcframework packages-*
echo "Python"
get https://github.com/beeware/Python-Apple-support/releases/download/3.14-b8/Python-3.14-iOS-support.b8.tar.gz c00c95c6f53878f70fcd60013249af4f8d23a0d6d5d428fd5b273c1a7114cdc4
tar xzf tmp/Python-3.14-iOS-support.b8.tar.gz Python.xcframework
echo "Requests and what it needs"
get $PY/a0/f4/c67b0b3f1b9245e8d266f0f112c500d50e5b4e83cb6f3b71b6528104182a/requests-2.34.2-py3-none-any.whl 2a0d60c172f83ac6ab31e4554906c0f3b3588d37b5cb939b1c061f4907e278e0
get $PY/2a/6c/4df62db7d535c9b55abf7dfc92f86f15234eb82f7f45ce9ffc2be9f70743/urllib3-2.8.1-py3-none-any.whl 12e17a1ecf5a4b92c85b50e43c624b039033bf0ffadb98f77cd8e53fa57b0435
get $PY/30/a7/caf58945e4b58d65a2e1600a58874c054186ed409c4ea39de423a0862dcb/idna-3.22-py3-none-any.whl 31a31af1332d71003834bba75d6ace36b5c68932a27e803d745d3fb0e78988e4
get $PY/6d/39/5eec3296860b94ac20bb8ed807725b88f6adfab3f343df592afd975f5f86/certifi-2026.11.20-py3-none-any.whl 7422df25243767b9877031a2248cb14d09ddac9beee846f4cef3d5c9191d488f
get $PY/d2/0d/07ab8eb9b7015274353eac2add4067bde1ab1b51912bbae505392905eedd/charset_normalizer-3.5.3-py3-none-any.whl 96e268b0cbda016ac519513294fcd17032264085b600abaac58b93049477e132
echo "NumPy"
get $PY/9f/6d/4902360230fd58409c55a7bbc97e2bb98f0c211f0273743231f7700fc467/numpy-2.6.0rc1-cp314-cp314-ios_17_0_arm64_iphoneos.whl 61124788b98be4b92e364f8b01772c30f79d2dcb3fb8ee6d1d5356c4010dd0f5
get $PY/30/4a/be6a8fd9fe48cd158d11aae942472c37c7f3d99ed29aca48c9e44b5d873c/numpy-2.6.0rc1-cp314-cp314-ios_17_0_arm64_iphonesimulator.whl 7a48e09cfeae0b6fe9216cab15dfca32b3f73ea4f7cbd48232212c6161bf67f0
for os in iphoneos iphonesimulator; do
    mkdir -p packages-$os
    for w in tmp/*-none-any.whl tmp/numpy-*_$os.whl; do unzip -q -o "$w" -d packages-$os; done
    find packages-$os -type d -name tests -prune -exec rm -rf {} +
    rm -rf packages-$os/numpy/f2py
done
rm -rf tmp; touch complete
