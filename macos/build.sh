#!/bin/bash
# macOS 앱 번들(build/Agent Usage.app)을 만든다. Python 코어와 그림은 번들 Resources 에 복사한다.
set -euo pipefail
cd "$(dirname "$0")"
root=..
app="build/Agent Usage.app"

swift build -c release
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources/assets"
cp "$(swift build -c release --show-bin-path)/AgentUsage" "$app/Contents/MacOS/AgentUsage"
cp Info.plist "$app/Contents/Info.plist"
rsync -a --exclude __pycache__ "$root/agent_usage" "$app/Contents/Resources/"
# 배포 zip 에 아이콘(MIT) 라이선스 고지가 같이 들어가야 한다.
cp "$root"/assets/*.png "$root"/assets/*.svg "$root"/assets/LobeHub-LICENSE "$app/Contents/Resources/assets/"
cp "$root"/LICENSE "$app/Contents/Resources/"
codesign --force --sign - "$app"
echo "$app"
