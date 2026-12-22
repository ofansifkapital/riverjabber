;;; client.el --- jabber.el as a scripted test client -*- lexical-binding: t; -*-

(dolist (dir (file-expand-wildcards "/usr/share/emacs/site-lisp/elpa*/*"))
  (when (file-directory-p dir) (add-to-list 'load-path dir)))
(require 'cl-lib)
(require 'jabber)
(require 'jabber-db)

(setq jabber-auto-reconnect nil
      jabber-account-list
      `(("alice@localhost/lab"
         (:password . "lab")
         (:network-server . "127.0.0.1")
         (:port . ,(string-to-number (getenv "LAB_PORT")))
         (:connection-type . network))))

(defvar lab-registered nil)

(defun lab-jc () (car jabber-connections))

(defun lab-register (gateway)
  (jabber-send-iq (lab-jc) gateway "set" '(query ((xmlns . "jabber:iq:register")))
                  (lambda (&rest _) (setq lab-registered t)) nil nil nil))

;; A yes or no answer, because connections do not print in one short line.
(defun lab-connected-p ()
  (and (lab-jc) (jabber-connection-active-p (lab-jc))))
(defun lab-registered-p () lab-registered)

(defun lab-join (room nick) (jabber-muc-join (lab-jc) room nick) nil)
(defun lab-joined (room) (jabber-muc-joined-p room (lab-jc)))

(defun lab-say (gateway text)
  (jabber-send-message (lab-jc) gateway nil text "chat"))

(defun lab-buffer (room) (jabber-muc-create-buffer (lab-jc) room))

(defun lab-send (room text)
  (with-current-buffer (lab-buffer room) (jabber-muc-send (lab-jc) text)))

(defun lab-shown (room text)
  "Count how often TEXT is on screen in ROOM."
  (with-current-buffer (lab-buffer room)
    (how-many (regexp-quote text) (point-min) (point-max))))

(defun lab-stored (peer pattern sender)
  "Count messages from PEER in the chat history that match, by nickname SENDER."
  (caar (sqlite-select
         (jabber-db-ensure-open)
         "SELECT count(*) FROM message WHERE peer = ? AND body LIKE ?
          AND ifnull(resource, '') LIKE ?"
         (list peer pattern sender))))
