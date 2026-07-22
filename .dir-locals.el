;; ~/.local/gits/riverjabber/.dir-locals.el
((nil . ((eval . (setq-local compile-command
                             (concat
			      "echo '=====Reinstall riverjabber:' && "
                              "~/.local/share/riverjabber/venv/bin/pip install -e /home/user/.local/gits/riverjabber --force-reinstall --no-deps"))))))
