;; ~/.local/gits/riverjabber/.dir-locals.el
((nil . ((eval . (setq-local compile-command
                             (concat
			      "echo '=====Nuking jabber files for a clean slate test:' && "
                              "rm -vrf ~/.local/share/gajim ~/.config/gajim ~/.cache/gajim && "
			      "echo '=====Reinstall riverjabber:' && "
                              "~/.local/share/riverjabber/venv/bin/pip install -e /home/user/.local/gits/riverjabber"))))))
