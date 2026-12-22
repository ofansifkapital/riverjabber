# Message flow findings (December 2026)

> Later decisions and live results are in
> [04-review-and-decisions.md](04-review-and-decisions.md), which takes precedence.

Evidence for the echo, loss and reaction bugs in
[01-orientation.md](01-orientation.md).

**Method.** I ran the unmodified gateway code from `master` (`7f15edf`) on Slidge
0.4.1, inside Slidge's own test harness. A fake `riverctl` stood in for River and
could deliver the echo before or after `message send` returned. No Freenet node,
Prosody or XMPP client was involved. So these results show what the gateway does
with a given input, not how often River produces that input.

## Results

| Test | Input | Result |
|---|---|---|
| a | You send `hello` once | Two archive rows: one from `romeo` with a random id and no River id, one from `romeo.MEmember` with the River id |
| b | Two sends, echo after the result | Both ids mapped correctly |
| b | Two sends, echo before the result | First message unmapped; the second is mapped to the first one's id |
| c | You react 👍 to Alice's message | Two stanzas, one from you and one from Alice |
| c | You change 👍😂 to 😂 | `react 😂` is sent again; `unreact 👍` is never sent |
| d | Your message arrives from another client | Archived, never shown live |
| e | A message dated 1 July arrives | Sent with no date, archived as now |
| f | The gateway restarts and River replays your message | Correctly ignored |

In test c the fake reports only the newest emoji, so ignore the emoji sets on
Alice's stanzas. The sender is what matters.

**jabber.el.** I passed the two archive rows from test a to jabber.el 0.16.0's
`jabber-db-store-message`. It stored them as two messages. A repeat of the first
row was merged correctly.

**Prototype.** I changed a scratch copy to hold a lock during sends, return the
`message_id`, and drop the author-based archiving. Tests a, b and d then gave the
wanted result. Test f got worse: the replay was shown as a duplicate, because
Slidge 0.4.1 archives your message without its River id.

## Where it is in the code

- `riverjabber/riverctl.py`, `send_message()`: discards riverctl's output,
  including the id.
- `riverjabber/__init__.py`, `RiverMUC.echo()`: queues ids after the send has
  returned, which is too late if the echo came first.
- `riverjabber/__init__.py`, `RiverMUC.on_react()`: treats the full emoji set as
  additions.
- `riverjabber/stream.py`, `handle_stream()`: archives the second copy, takes
  the message's author as the reactor, and ignores `timestamp`.

Also in `handle_stream()`, from reading only:

- An error leaves the old `riverctl` process running while a new one starts.
- A message that always fails causes an endless restart loop.
- riverctl's stderr is thrown away and its exit code is not logged, so upgrade
  warnings and status 75 are invisible.

## Running it again

Save the two files below in one directory and make `riverctl` executable. In a
virtual environment with `slidge==0.4.1` and `pytest`:

```sh
HOME="${PWD}/home" RIVERCTL_PATH="${PWD}/riverctl" \
  PYTHONPATH=/path/to/riverjabber python -m pytest -q -s test_repro.py
```

The tests print what happened; they do not assert anything yet.

### `riverctl` (fake)

```python
#!/usr/bin/env python3
# Fake riverctl: a file is the "room"; `mode` decides whether the stream sees a sent message before `send` returns.
import sys, os, json, time
D=os.environ["FAKE_DIR"]; E=D+"/events.jsonl"; a=sys.argv[1:]
KEY="RoomKeyAAAAbbbbCCCC"; ME="MEmember"
def emit(o):
    with open(E,"a") as f: f.write(json.dumps(o)+"\n")
def ev(mid,author,nick,content,**k):
    return dict(type="message",message_id=str(mid),room=KEY,author=author,nickname=nick,content=content,timestamp="2026-07-01T10:00:00+00:00",edited=False,reply_to=None,reactions={},**k)
if "list" in a and "room" in a:
    print(json.dumps([dict(name="Test",owner_key=KEY,self_member_id=ME)]))
elif "stream" in a:
    open(E,"a").close(); f=open(E)
    while True:
        l=f.readline()
        if l: sys.stdout.write(l); sys.stdout.flush()
        else: time.sleep(0.02)
elif "send" in a:
    text=a[-1]; mode=open(D+"/mode").read().strip(); mid=int(time.time()*1e6)
    e=ev(mid,ME,"romeo",text)
    if mode=="echo_first":
        emit(e); time.sleep(0.5); print(json.dumps(dict(status="success",message_id=str(mid))))
    else:
        print(json.dumps(dict(status="success",message_id=str(mid)))); sys.stdout.flush()
        if os.fork()==0:
            os.close(0);os.close(1);os.close(2); time.sleep(0.5); emit(e)
elif "react" in a or "unreact" in a:
    with open(D+"/calls","a") as f: f.write(" ".join(a[a.index("message")+1:])+"\n")
    if "react" in a:
        emit(dict(type="reaction",message_id=a[-2],room=KEY,author="ALICExxx",nickname="alice",timestamp="2026-07-01T10:00:00+00:00",reactions={a[-1]:1},reactors={a[-1]:[ME]}))
```

### `test_repro.py`

```python
import asyncio, json, os, tempfile
from slixmpp import JID
from slidge.util import SubclassableOnce
SubclassableOnce.TEST_MODE = True
from slidge.util.test import SlidgeTest
import riverjabber
from riverjabber import RiverGateway, RiverSession, RiverRoster, RiverBookmarks, RiverMUC, RiverParticipant
KEY="roomkeyaaaabbbbcccc"
ROOM=f"{KEY}@aim.shakespeare.lit"
from sqlalchemy import text as sql

class TestRepro(SlidgeTest):
    plugin = dict(G=RiverGateway,S=RiverSession,R=RiverRoster,B=RiverBookmarks,M=RiverMUC,P=RiverParticipant)
    def setUp(self):
        self.d=tempfile.mkdtemp(); os.environ["FAKE_DIR"]=self.d; self.mode("reply_first")
        super().setUp(); self.db_engine.echo=False
        self._add_slidge_user()
        self.muc=self.get_joined_muc(KEY)
        async def go():
            self.task=asyncio.create_task(self.muc.stream_from_river()); await asyncio.sleep(0.8)
        self.run_coro(go()); self.drain()
    def tearDown(self):
        async def stop():
            self.task.cancel()
            for p in self.muc.session._stream_procs.values():
                p.kill(); await p.wait()
        self.run_coro(stop()); super().tearDown()
    def mode(self,m): open(self.d+"/mode","w").write(m)
    def emit(self,**o):
        base=dict(type="message",room="x",timestamp="2026-07-01T10:00:00+00:00",edited=False,reply_to=None,reactions={})
        with open(self.d+"/events.jsonl","a") as f: f.write(json.dumps({**base,**o})+"\n")
    def drain(self):
        out=[]
        while (s:=self.next_sent()) is not None: out.append(s)
        return out
    def spin(self,t=1.4): self.run_coro(asyncio.sleep(t))
    def say(self,body,id):
        self.recv(f"<message type='groupchat' from='romeo@shakespeare.lit/gajim' to='{ROOM}' id='{id}'><body>{body}</body></message>"); self.spin()
    def rows(self):
        with self.xmpp.store.session() as o:
            return [tuple(r) for r in o.execute(sql("select stanza_id,legacy_id,author_jid,timestamp from mam order by id"))]
    def table(self,t):
        with self.xmpp.store.session() as o: return [tuple(r) for r in o.execute(sql(f"select * from {t}"))]
    def show(self,title,msgs):
        print("\n##",title)
        for m in msgs:
            if m.name=="message": print("  LIVE from",m["from"].resource or "(room)","body=",repr(m["body"]),"stanza-id=",m["stanza_id"]["id"], "reactions=",[r["value"] for r in m["reactions"]] if "reactions" in m else None, "delay=",m["delay"]["stamp"] if "delay" in m else None)
    def tables(self): 
        from sqlalchemy import inspect
        return inspect(self.db_engine).get_table_names()
    def test_a_double_archive(self):
        self.say("hello","c1"); self.show("A one message sent once",self.drain())
        for r in self.rows(): print("  MAM",r)
    def test_b_order(self):
        for m in ("reply_first","echo_first"):
            self.mode(m)
            self.say(f"{m}-one",f"{m}-1"); self.say(f"{m}-two",f"{m}-2")
        self.drain(); ids={r[1]:None for r in self.rows()}
        with self.xmpp.store.session() as o:
            bodies={r[0]:r[1] for r in o.execute(sql("select legacy_id,stanza from mam where legacy_id is not null"))}
        import re
        print("\n## B which client id each River message is mapped to")
        for t in self.tables():
            if "origin" in t:
                for r in self.table(t): 
                    b=next((re.search("<body>(.*?)</body>",v).group(1) for k,v in bodies.items() if k in map(str,r)),None); print("  ",t,"River message",repr(b),"->",r)
    def test_c_reaction(self):
        self.emit(message_id="777",author="ALICExxx",nickname="alice",content="hi"); self.spin(.5); self.show("C alice's message",self.drain())
        for em in ("<reaction>👍</reaction>","<reaction>👍</reaction><reaction>😂</reaction>","<reaction>😂</reaction>"):
            self.recv(f"<message type='groupchat' from='romeo@shakespeare.lit/gajim' to='{ROOM}' id='r1'><reactions xmlns='urn:xmpp:reactions:0' id='777'>{em}</reactions></message>")
            self.spin(1.2); self.show("C client sets "+em,self.drain())
        print("  riverctl calls:",open(self.d+"/calls").read().split("\n"))
    def test_d_other_client(self):
        self.emit(message_id="888",author="MEmember",nickname="romeo",content="typed in web UI"); self.spin(.5)
        self.show("D own message from the web UI (LIVE lines expected below if shown)",self.drain()); print("  MAM",self.rows())
    def test_e_time(self):
        self.emit(message_id="999",author="ALICExxx",nickname="alice",content="old, July 1st"); self.spin(.5)
        self.show("E River timestamp is 2026-07-01",self.drain()); print("  MAM",self.rows())
    def test_f_replay_after_restart(self):
        self.say("hello","c1"); self.drain()
        line=[l for l in open(self.d+"/events.jsonl") if "hello" in l][0]
        self.muc.session._seen_ids.clear()   # what a gateway restart does to the in-memory cache
        with open(self.d+"/events.jsonl","a") as f: f.write(line)
        self.spin(.5); self.show("F replay after restart (LIVE = duplicate)",self.drain()); print("  MAM rows",len(self.rows()))
```
