;; ~/.local/gits/riverjabber/.dir-locals.el
((nil . ((eval . (setq-local compile-command
                             (concat
			      "echo '=====Reinstall riverjabber:' && "
                              "~/.local/share/riverjabber/venv/bin/pip install -e /home/user/.local/gits/riverjabber --force-reinstall --no-deps"
                              " && echo '=====Copy config files:' && "
                              "cp --verbose /home/user/.local/gits/riverjabber/deploy/riverjabber.service ~/.config/systemd/user/"
                              " && cp --verbose /home/user/.local/gits/riverjabber/deploy/prosody.service ~/.config/systemd/user/"
                              " && mkdir -p ~/.config/prosody"
                              " && cp --verbose /home/user/.local/gits/riverjabber/deploy/prosody.cfg.lua ~/.config/prosody/"
                              " && echo '=====Reload systemd:' && "
                              "systemctl --user daemon-reload"))))))
