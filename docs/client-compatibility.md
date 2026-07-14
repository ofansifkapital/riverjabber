# XMPP Client Compatibility

| Client    | Status      | Notes |
|-----------|-------------|-------|
| Gajim     | ✅ Works    | Basic messaging and MUC operations work. ⚠ The `xmpp:` link in the join reply triggers a Gajim disco-info assertion bug. Workaround: join MUC manually via Ctrl+N with the lowercased owner key JID. |
| Profanity | ⚠ Works with care | Basic messaging and MUC operations work. ⚠ Cannot `/msg` a gateway component JID (bare domain without `@`). Profanity's parser blocks bare-domain messages as invalid. See workarounds below. ⚠ `/join` MUST use the lowercased owner key. Freenet owner keys are case-sensitive base58 strings, but XMPP localparts are case-insensitive per RFC 7622 §3.1. Slidge's `by_legacy_id()` normalizes to lowercase, so `/join` must match the stored lowercased key. |
| jabber.el | ✅ Works    | Basic messaging and MUC operations work. Previously crashed on roster IQ containing the gateway component JID — this was a jabber.el bug, now fixed upstream. See [guides/jabber-el-setup.org](guides/jabber-el-setup.org) for setup guide. |

## Profanity workarounds

### Cannot message the gateway component JID

Profanity cannot `/msg` a gateway component JID (bare domain without
`@`). Profanity's parser blocks bare-domain messages as invalid.

**Workaround A** (if gateway already in roster): Open `/xmlconsole`
and send a raw message stanza as a single unbroken line:

```xml
<message type='chat' to='riverjabber.localhost'><body>ping</body></message>
```

This opens a chat window in Profanity, after which normal messaging
works.

**Workaround B** (if gateway not in roster yet): Register via raw XML
using `/xmlconsole` — send the XEP-0077 stanza as a single unbroken
line:

```xml
<iq type='set' to='riverjabber.localhost' id='reg1'><query xmlns='jabber:iq:register' /></iq>
```

After registration, authorize mutual presence (`/sub allow` +
`/sub request`). Then `/msg` to the gateway works normally and ad-hoc
commands are usable. Tested on live system (2026-06-04).

### /join requires lowercased owner key

```
❌ /join 4uNUKFzZQCnzo4K2...@riverjabber   (mixed case → chat window never opens)
✅ /join 4unukfzzqcnzo4k2...@riverjabber   (lowercase → chat window opens, 100
                                             historical messages load correctly)
```

The stream listener starts successfully either way:
`get_real_owner_key()` performs a case-insensitive match against
`riverctl room list` to recover the real key for the stream subprocess.
However, only the lowercased JID triggers the room window in Profanity.
