;;; client.el --- jabber.el as a scripted test client -*- lexical-binding: t; -*-

(dolist (dir (file-expand-wildcards "/usr/share/emacs/site-lisp/elpa*/*"))
  (when (file-directory-p dir) (add-to-list 'load-path dir)))
(require 'cl-lib)
(require 'jabber)
(require 'jabber-db)

(setq jabber-auto-reconnect nil
      jabber-account-list
      (mapcar (lambda (name)
                `(,(concat name "@localhost/lab")
                  (:password . "lab")
                  (:network-server . "127.0.0.1")
                  (:port . ,(string-to-number (getenv "LAB_PORT")))
                  (:connection-type . network)))
              '("alice" "dave")))

(defvar lab-registered nil)
(defvar lab-account "alice@localhost")

(defun lab-use (name)
  "Do everything from now on as NAME."
  (setq lab-account (concat name "@localhost")
        lab-registered nil))

(defun lab-jc ()
  (cl-find lab-account jabber-connections
           :key #'jabber-connection-bare-jid :test #'equal))

(defun lab-register (gateway)
  "Register once: a second try, while the first is busy, would stop Slidge."
  (unless lab-registered
    (setq lab-registered 'waiting)
    (jabber-send-iq (lab-jc) gateway "set" '(query ((xmlns . "jabber:iq:register")))
                    (lambda (&rest _) (setq lab-registered t)) nil
                    (lambda (&rest _) (setq lab-registered nil)) nil)))

;; A yes or no answer, because connections do not print in one short line.
(defun lab-connected-p ()
  (and (lab-jc) (jabber-connection-active-p (lab-jc))))
(defun lab-registered-p () lab-registered)

(defun lab-join (room nick) (jabber-muc-join (lab-jc) room nick) nil)
(defun lab-leave (room) (jabber-muc-leave (lab-jc) room) nil)
(defun lab-joined (room) (jabber-muc-joined-p room (lab-jc)))

(defun lab-people (room)
  "The names of the people in ROOM."
  (mapconcat #'car (cdr (assoc room jabber-muc-participants)) " "))

;; What jabber.el itself uses as our name, and to list the people in a room.
(defun lab-nick (room) (jabber-muc-nickname room (lab-jc)))
(defun lab-person (room nick)
  "The affiliation and address of NICK in ROOM, or nil."
  (when-let* ((person (jabber-muc-participant-plist room nick)))
    (format "%s %s" (plist-get person 'affiliation) (plist-get person 'jid))))

(defun lab-say (gateway text)
  (jabber-send-message (lab-jc) gateway nil text "chat"))

;; Everything below takes a person's address too. Those have a dot.
(defun lab-person-p (address) (string-search "." (jabber-jid-username address)))

(defun lab-buffer (address)
  (if (lab-person-p address)
      (jabber-chat-create-buffer (lab-jc) address)
    (jabber-muc-create-buffer (lab-jc) address)))

(defun lab-send (address text)
  (with-current-buffer (lab-buffer address)
    (if (lab-person-p address)
        (jabber-chat-send (lab-jc) text)
      (jabber-muc-send (lab-jc) text)))
  nil)

(defun lab-disconnect () (jabber-disconnect-one (lab-jc)) nil)
(defun lab-connect () (jabber-connect-all) nil)

(defun lab-correct (room text)
  "Change my last message in ROOM to TEXT."
  (with-current-buffer (lab-buffer room)
    (cl-letf (((symbol-function 'read-string) (lambda (&rest _) text)))
      (jabber-correct-last-message)))
  nil)

(defun lab-reply (room text answer)
  "Reply with ANSWER to the message with TEXT in ROOM."
  (with-current-buffer (lab-buffer room)
    (goto-char (point-min))
    (search-forward text)
    (jabber-chat-reply)
    (goto-char (point-max))
    (insert answer)
    (jabber-chat-buffer-send))
  nil)

(defun lab-delete (room text)
  "Delete the message with TEXT in ROOM."
  (with-current-buffer (lab-buffer room)
    (goto-char (point-min))
    (search-forward text)
    (cl-letf (((symbol-function 'read-string) (lambda (&rest _) "")))
      (jabber-moderation-retract)))
  nil)

(defun lab-deleted (room text)
  "Count messages with TEXT that jabber.el keeps in its history as deleted."
  (caar (sqlite-select
         (jabber-db-ensure-open)
         "SELECT count(*) FROM message
          WHERE account = ? AND peer = ? AND body = ? AND retracted = 1"
         (list lab-account room text))))

;; What jabber.el stores, and also what it shows after a restart.
(defun lab-react (room text reaction)
  "Add my REACTION to the message with TEXT in ROOM, or take it back."
  (with-current-buffer (lab-buffer room)
    (goto-char (point-min))
    (search-forward text)
    (cl-letf (((symbol-function 'completing-read) (lambda (&rest _) reaction)))
      (jabber-reactions-react-at-point-or-insert)))
  nil)

(defun lab-reactions (room text)
  "Who reacted to the message with TEXT in ROOM, and with what, sorted."
  (string-join
   (sort (mapcar (lambda (row) (string-remove-prefix (concat room "/") (car row)))
                 (sqlite-select
                  (jabber-db-ensure-open)
                  "SELECT sender || ' ' || reaction FROM message_reaction
                   JOIN message ON message.id = message_id
                   WHERE account = ? AND peer = ? AND body = ?"
                  (list lab-account room text)))
         #'string<)
   ", "))

(defun lab-notices (room text)
  "Count the notices with TEXT in ROOM, also those that jabber.el hides."
  (with-current-buffer (lab-buffer room)
    (length (ewoc-collect jabber-chat-ewoc
                          (lambda (data)
                            (and (eq (car data) :muc-notice)
                                 (string-search text (cadr data))))))))

(defun lab-shown (room text)
  "Count how often TEXT is on screen in ROOM."
  (with-current-buffer (lab-buffer room)
    (how-many (regexp-quote text) (point-min) (point-max))))

(defun lab-stored (room text nick)
  "Count TEXT from NICK, an SQL pattern, in the chat history of ROOM."
  (caar (sqlite-select
         (jabber-db-ensure-open)
         "SELECT count(*) FROM message
          WHERE account = ? AND peer = ? AND body = ? AND resource LIKE ?"
         (list lab-account room text nick))))

(defun lab-direct (person text)
  "Count the messages in the chat history with PERSON that say exactly TEXT."
  (caar (sqlite-select
         (jabber-db-ensure-open)
         "SELECT count(*) FROM message WHERE account = ? AND peer = ? AND body = ?"
         (list lab-account person text))))

(defun lab-stored-like (room text)
  "Count messages that contain TEXT in the chat history of ROOM."
  (caar (sqlite-select
         (jabber-db-ensure-open)
         "SELECT count(*) FROM message WHERE account = ? AND peer = ? AND body LIKE ?"
         (list lab-account room (concat "%" text "%")))))

(defun lab-time (room text)
  "The time of TEXT in the chat history of ROOM, in seconds since 1970."
  (caar (sqlite-select
         (jabber-db-ensure-open)
         "SELECT timestamp FROM message WHERE account = ? AND peer = ? AND body = ?"
         (list lab-account room text))))

(defun lab-last-reply (gateway)
  (caar (sqlite-select
         (jabber-db-ensure-open)
         "SELECT body FROM message
          WHERE account = ? AND peer = ? AND direction = 'in' ORDER BY id DESC"
         (list lab-account gateway))))
