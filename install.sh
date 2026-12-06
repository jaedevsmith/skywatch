#!/usr/bin/env bash
# SkyWatch installer for Raspberry Pi OS (Lite or Desktop).
# Run from the skywatch folder:  bash install.sh
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
USER_NAME="${SUDO_USER:-$USER}"
HOME_DIR="$(getent passwd "$USER_NAME" | cut -d: -f6)"

echo ">> Installing packages"
sudo apt-get update
sudo apt-get install -y python3-pygame python3-requests python3-evdev python3-sgp4 fonts-dejavu-core

echo ">> Giving $USER_NAME access to the screen and touchscreen"
sudo usermod -aG video,render,input "$USER_NAME"

echo ">> Letting SkyWatch change WiFi and reboot/shut down without a password"
SUDOERS=/etc/sudoers.d/skywatch
echo "$USER_NAME ALL=(root) NOPASSWD: /usr/bin/nmcli, /usr/bin/systemctl poweroff, /usr/bin/systemctl reboot" \
    | sudo tee "$SUDOERS" >/dev/null
sudo chmod 440 "$SUDOERS"
sudo visudo -cf "$SUDOERS" >/dev/null || { echo "sudoers check failed, removing"; sudo rm -f "$SUDOERS"; }

if [ "$(systemctl get-default)" = "graphical.target" ]; then
    # Desktop image: launch fullscreen when the desktop logs in.
    echo ">> Desktop detected - adding a login autostart entry"
    mkdir -p "$HOME_DIR/.config/autostart"
    cat > "$HOME_DIR/.config/autostart/skywatch.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=SkyWatch
Exec=/usr/bin/python3 $DIR/skywatch.py
X-GNOME-Autostart-enabled=true
EOF
    chown -R "$USER_NAME": "$HOME_DIR/.config/autostart"
    echo ">> Done. Reboot and it starts on its own:  sudo reboot"
else
    # Lite image: draw straight to the framebuffer (no desktop) via a systemd service.
    echo ">> Lite (no desktop) detected - installing systemd service"
    sed -e "s|__USER__|$USER_NAME|g" -e "s|__DIR__|$DIR|g" "$DIR/skywatch.service" \
        | sudo tee /etc/systemd/system/skywatch.service >/dev/null
    sudo systemctl daemon-reload
    sudo systemctl enable skywatch
    sudo systemctl restart skywatch
    echo ">> Done. Reboot and it starts on its own:  sudo reboot"
    echo "   Logs:     journalctl -u skywatch -f"
    echo "   Restart:  sudo systemctl restart skywatch"
fi
