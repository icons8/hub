"""Page timelines (timeline.js): a late reply, another server run, a session with the same name and a stuck fetch, on
synthetic snapshots and a fake fetch with a manual clock."""
import tests  # noqa: F401
from pathlib import Path
import subprocess
import unittest

from modules.testchrome import chrome as testchrome

ROOT = Path(__file__).resolve().parents[1]
NODE, NODE_WHY = testchrome.node()   # Node 22+ (global navigator, WebSocket)


@unittest.skipUnless(NODE, NODE_WHY or "Node is required for the timeline transport fixture")
class TimelineGuards(unittest.TestCase):
    def js(self, body):
        prelude = r'''
import assert from 'node:assert/strict';
import fs from 'node:fs';
let now=0, serial=0, timers=new Map(), calls=[], renders=0;
globalThis.setTimeout=(fn,ms=0)=>{const id=++serial;timers.set(id,{fn,at:now+ms});return id;};
globalThis.clearTimeout=id=>timers.delete(id);
Date.now=()=>now;
globalThis.setInterval=()=>0;globalThis.t=k=>k;   // backoff.js counts down on the page; here only its pauses are needed
const backoff=await import('data:text/javascript;base64,'+Buffer.from(fs.readFileSync('modules/web/static/js/backoff.js','utf8').replace(/import[^;]+;/g,'')).toString('base64'));
Object.assign(globalThis,backoff);   // timeline.js imports from backoff.js: the import is stripped below
globalThis.S={snap:{epoch:'one',sessions:[{name:'sample',session_id:'first'}],timeline_rev:{sample:1},timelines:{}},reading:()=>false,selected:'sample'};
globalThis.renderLive=globalThis.renderSoon=()=>{renders++;};
const kept=[];globalThis.keepMsgs=records=>{kept.push(records);};   // state.js: the delivery records a feed brings
globalThis.msgOf=()=>undefined;
const waitsEnded=[];globalThis.feedSkeletonDone=name=>{waitsEnded.push(name);};   // skeleton.js: its import is stripped below
globalThis.fetch=(url,options)=>new Promise((resolve,reject)=>calls.push({url,options,resolve,reject}));
const source=fs.readFileSync('modules/web/static/js/timeline.js','utf8').replace(/import[^;]+;/g,'');
const m=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
const settle=async()=>{for(let i=0;i<30;i++)await Promise.resolve();};
const tick=async ms=>{now+=ms;for(const [id,t] of [...timers])if(t.at<=now){timers.delete(id);t.fn();}await settle();};
const data=(rev=1,extra={})=>({epoch:S.snap.epoch,rev,full:true,older:false,items:[{k:1,kind:'out',text:'synthetic-'+rev}],...extra});
const answer=async(index,body=data())=>{calls[index].resolve({ok:true,json:async()=>body});await settle();};
'''
        result = subprocess.run([NODE, "--input-type=module", "-e", prelude + body],
                                cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr[-4000:])

    def test_a_hub_still_reading_its_journal_is_loading_not_failed(self):
        # right after a start the page has its list and /api/timeline says 503 until the journal is read: "Connecting to
        # the hub" over a working hub, and pauses grown to half a minute after the feeds were there
        self.js(r'''
for(let i=0;i<9;i++){
  const p=m.sync('sample');calls.at(-1).resolve({ok:false,status:503});await p;
  assert.equal(m.failed('sample'),false);assert.equal(m.loaded('sample'),false);
  assert.ok(m.nextTry('sample')-now<=1000);now+=1000;timers.clear();
}
let p=m.sync('sample');calls.at(-1).reject(new Error('network'));await p;
assert.equal(m.failed('sample'),true);
now+=60000;timers.clear();p=m.sync('sample');await answer(calls.length-1);await p;
assert.equal(m.loaded('sample'),true);assert.equal(m.failed('sample'),false);
S.snap.timeline_rev.sample=2;p=m.sync('sample');calls.at(-1).resolve({ok:false,status:503});await p;
assert.equal(m.failed('sample'),true);   // a chat on screen that did not refresh says so, with its button
''')

    def test_new_epoch_shows_old_rows_until_its_whole_feed_and_never_accepts_a_late_response(self):
        # a restart of the page server (a new epoch) used to drop the open chat at once: it went empty under the
        # reader ("Loading the feed…", a dark void on a phone while it scrolled) and was drawn anew from its top. The
        # same conversation's rows now stay on the screen until the new run's whole feed replaces them; a late reply of
        # the old run changes nothing, and the new run's feed is asked whole (since=0), never merged with the old rows
        self.js(r'''
await (async()=>{const p=m.sync('sample');await answer(0);await p;})();
assert.equal(m.loaded('sample'),true);
S.snap.timeline_rev.sample=2;const old=m.sync('sample');const obsolete=data(2);
S.snap={...S.snap,epoch:'two',timeline_rev:{sample:1},timelines:{}};m.adopt(S.snap);
assert.equal(S.snap.timelines.sample[0].text,'synthetic-1');assert.equal(m.loaded('sample'),false);
const current=m.sync('sample');await settle();assert.equal(calls.length,3);
const q=new URL(calls[2].url,'http://x').searchParams;assert.equal(q.get('since'),'0');
await answer(1,obsolete);await old;assert.equal(S.snap.timelines.sample[0].text,'synthetic-1');assert.equal(m.loaded('sample'),false);
await answer(2,data(1,{items:[{k:7,kind:'out',text:'run-two'}]}));await current;
assert.deepEqual(S.snap.timelines.sample.map(it=>it.text),['run-two']);assert.equal(m.loaded('sample'),true);
''')

    def test_a_carried_feed_that_failed_waits_its_pause_and_keeps_the_rows_above_the_new_window(self):
        self.js(r'''
S.reading=()=>true;
const row=(seq,k,text)=>({seq,k,kind:'out',text});
await (async()=>{const p=m.sync('sample');await answer(0,data(1,{items:[1,2,3,4,5].map(i=>row(i,i,'old-'+i))}));await p;})();
S.snap={...S.snap,epoch:'two',timeline_rev:{sample:1},timelines:{}};m.adopt(S.snap);
// the whole feed of the new run fails: a pause before the next try (not one per snapshot), the old rows stay drawn
let p=m.sync('sample');await settle();calls[1].reject(new Error('offline'));await p;
assert.equal(m.failed('sample'),true);assert.ok(m.nextTry('sample')>now);
m.sync('sample');await settle();assert.equal(calls.length,2);
assert.deepEqual(S.snap.timelines.sample.map(it=>it.text),['old-1','old-2','old-3','old-4','old-5']);
await tick(60000);await settle();assert.equal(calls.length,3);
// it comes with only its last rows: the ones above them stay, numbered below them, in order
await answer(2,data(1,{items:[row(4,40,'new-4'),row(5,41,'new-5'),row(6,42,'new-6')]}));await settle();
const got=S.snap.timelines.sample;
assert.deepEqual(got.map(it=>it.text),['old-1','old-2','old-3','new-4','new-5','new-6']);
assert.deepEqual(got.map(it=>it.k),[39.25,39.5,39.75,40,41,42]);assert.equal(m.loaded('sample'),true);
''')

    def test_a_change_above_the_rows_held_is_not_put_on_top_of_them(self):
        # the page opened the chat with its newest rows; a step above them ends: as the first row of the feed it would hide
        # the rows in between ("Show earlier" asks for what is before the first one)
        self.js(r'''
const row=(k,text='t'+k)=>({seq:k,k,kind:'out',text});
const first=m.sync('sample');await answer(0,data(1,{items:[row(5),row(6)]}));await first;
S.snap.timeline_rev.sample=2;const p=m.sync('sample');await settle();
await answer(1,data(2,{full:false,items:[row(2),row(5,'edited'),row(7)]}));await p;
assert.deepEqual(S.snap.timelines.sample.map(it=>it.text),['edited','t6','t7']);
''')

    def test_a_feed_that_outran_the_page_replaces_it_and_the_earlier_rows_loaded(self):
        self.js(r'''
const row=(k)=>({seq:k,k,kind:'out',text:'t'+k});const tops=[];
S.trimmed=(name)=>{tops.push(S.snap.timelines[name][0].k);};S.reading=()=>true;
const get=async(rev,items)=>{S.snap.timeline_rev.sample=rev;const n=calls.length,p=m.sync('sample');await settle();await answer(n,data(rev,{items}));await p;};
await get(1,[]);await get(2,[row(1),row(2)]);
assert.deepEqual(tops,[]);                          // a feed that had no rows: what was loaded above it still joins up
await get(3,[row(9),row(10)]);
assert.deepEqual(S.snap.timelines.sample.map(it=>it.k),[9,10]);assert.deepEqual(tops,[9]);   // told once the new feed is in
''')

    def test_a_session_with_no_conversation_id_is_not_carried(self):
        self.js(r'''
S.snap={...S.snap,sessions:[{name:'sample'}]};
await (async()=>{const p=m.sync('sample');await answer(0);await p;})();
S.snap={...S.snap,epoch:'two',timeline_rev:{sample:1},timelines:{}};m.adopt(S.snap);
assert.equal(S.snap.timelines.sample,undefined);
''')

    def test_a_kept_feed_of_an_earlier_run_is_drawn_and_asked_whole(self):
        # the phone app's kept feeds (its first screen, its own store) seeded by a live snapshot of a newer page server
        # run: the chat is drawn at once from them and asked whole; a feed of another conversation is not seeded
        self.js(r'''
const key=(epoch,sid)=>JSON.stringify([epoch,'sample',sid]);
S.snap={...S.snap,epoch:'two',timeline_rev:{sample:5},timelines:{}};
m.seedFeeds([{name:'sample',key:key('one','first'),epoch:'one',rev:9,items:[{k:3,kind:'out',text:'kept'}],older:true}],S.snap);
assert.equal(S.snap.timelines.sample[0].text,'kept');assert.equal(m.loaded('sample'),false);
const p=m.sync('sample');await settle();assert.equal(new URL(calls[0].url,'http://x').searchParams.get('since'),'0');
await answer(0,data(5,{items:[{k:1,kind:'out',text:'whole'}]}));await p;
assert.deepEqual(S.snap.timelines.sample.map(it=>it.text),['whole']);assert.equal(m.loaded('sample'),true);
const s2={...S.snap,timelines:{}};
m.seedFeeds([{name:'sample',key:key('one','other'),epoch:'one',rev:9,items:[{k:3,kind:'out',text:'not-this-talk'}]}],s2);
assert.deepEqual(s2.timelines.sample.map(it=>it.text),['whole']);assert.equal(m.loaded('sample'),true);
''')

    def test_a_feed_that_arrives_ends_the_wait_of_its_plates_and_a_failed_one_does_not(self):
        self.js(r'''
const first=m.sync('sample');await settle();calls[0].reject(new Error('offline'));await first;
assert.equal(m.failed('sample'),true);assert.deepEqual(waitsEnded,[]);
m.sync('sample');await tick(60000);await settle();assert.ok(calls.length>=2);
await answer(calls.length-1);assert.equal(m.failed('sample'),false);assert.deepEqual(waitsEnded,['sample']);
''')

    def test_same_name_replacement_and_removal_reject_old_cache_and_pending_reads(self):
        self.js(r'''
const old=m.sync('sample'),obsolete=data();
S.snap={...S.snap,sessions:[{name:'sample',session_id:'replacement'}]};m.adopt(S.snap);
const current=m.sync('sample');await settle();assert.equal(calls.length,2);
await answer(0,obsolete);await old;assert.equal(S.snap.timelines.sample,undefined);
await answer(1);await current;assert.equal(m.loaded('sample'),true);
S.snap.sessions=[];m.adopt(S.snap);assert.equal(S.snap.timelines.sample,undefined);assert.equal(m.loaded('sample'),false);
await m.sync('sample');assert.equal(calls.length,2);
''')

    def test_timeout_releases_a_hung_fetch_retries_after_growing_pauses_and_ignores_its_late_success(self):
        self.js(r'''
const old=m.sync('sample');await settle();await tick(15000);await old;
assert.equal(calls[0].options.signal.aborted,true);assert.equal(m.failed('sample'),true);
assert.equal(calls.length,1);assert.equal(timers.size,1);   // no retry before the pause (1 s) is over
await tick(500);assert.equal(calls.length,1);
await tick(500);await settle();assert.equal(calls.length,2);   // the retry; this one hangs too
await tick(15000);await settle();assert.equal(m.failed('sample'),true);
await tick(900);assert.equal(calls.length,2);   // the second pause is 1 s as well, the third is 2 s
await tick(100);await settle();assert.equal(calls.length,3);
await answer(2,data(2));await answer(0,data(1));await answer(1,data(1));
assert.equal(S.snap.timelines.sample[0].text,'synthetic-2');assert.equal(m.failed('sample'),false);assert.equal(timers.size,0);
''')

    def test_timeout_also_covers_a_hung_json_body(self):
        self.js(r'''
let body;const pending=m.sync('sample');calls[0].resolve({ok:true,json:()=>new Promise(resolve=>{body=resolve;})});await settle();
await tick(15000);await pending;assert.equal(m.failed('sample'),true);assert.equal(m.loaded('sample'),false);
body(data());await settle();assert.equal(S.snap.timelines.sample,undefined);assert.equal(timers.size,1);   // only the retry after the pause
''')

    def test_invalid_epoch_revision_rows_and_cold_delta_never_replace_a_valid_cache(self):
        self.js(r'''
let p=m.sync('sample');await answer(0);await p;
for(const invalid of [data(2,{epoch:'other'}),data(0),data(2,{items:null}),data(2,{full:false,items:[{k:'bad',kind:'out'}]})]){
 S.snap.timeline_rev.sample=2;m.retry('sample');await answer(calls.length-1,invalid);
 assert.equal(S.snap.timelines.sample[0].text,'synthetic-1');assert.equal(m.failed('sample'),true);
}
S.snap={...S.snap,epoch:'two'};m.adopt(S.snap);p=m.sync('sample');await answer(calls.length-1,data(2,{full:false}));await p;
// the old run's rows stay drawn (carried over), the new run's rows are never merged into them
assert.equal(m.loaded('sample'),false);assert.deepEqual(S.snap.timelines.sample.map(it=>it.text),['synthetic-1']);
''')

    def test_response_must_reach_captured_revision_but_not_a_later_snapshot(self):
        self.js(r'''
let p=m.sync('sample');await answer(0);await p;
S.snap.timeline_rev.sample=2;p=m.sync('sample');
await answer(1,data(1,{items:[{k:1,kind:'out',text:'stale overwrite'}]}));await p;
assert.equal(m.failed('sample'),true);assert.equal(S.snap.timelines.sample[0].text,'synthetic-1');
m.retry('sample');S.snap.timeline_rev.sample=3;m.sync('sample');
await answer(2,data(2));
assert.equal(m.failed('sample'),false);assert.equal(S.snap.timelines.sample[0].text,'synthetic-2');
await tick(300);assert.equal(calls.length,4);await answer(3,data(3));
assert.equal(S.snap.timelines.sample[0].text,'synthetic-3');
''')

    def test_incremental_merge_reading_retention_deferred_sync_and_old_server_are_preserved(self):
        self.js(r'''
let p=m.sync('sample');await answer(0,data(1,{items:Array.from({length:400},(_,k)=>({k,kind:'out',text:'row'}))}));await p;
S.reading=()=>true;S.snap.timeline_rev.sample=2;p=m.sync('sample');m.sync('sample');
assert.match(calls[1].url,/since=1&epoch=one/);
await answer(1,data(2,{full:false,items:[{k:400,kind:'out',text:'next'}]}));await p;
assert.equal(S.snap.timelines.sample.length,401);await tick(300);assert.equal(calls.length,2);
S.snap={sessions:[{name:'sample'}],timelines:{sample:[{k:9,text:'legacy'}]}};m.adopt(S.snap);await m.sync('sample');
assert.equal(m.loaded('sample'),true);assert.equal(S.snap.timelines.sample[0].text,'legacy');assert.equal(calls.length,2);
''')

    # PR #425 review: the Fibonacci pause of a feed that did not load must not swallow a press, stall a loaded feed,
    # leave a timer behind or fetch a feed nobody looks at
    FAIL = "const fail=async i=>{calls[i].reject(new Error('down'));await settle();};\n"

    def test_a_press_during_a_failing_fetch_is_one_more_fetch_after_it(self):
        self.js(self.FAIL + r'''
m.sync('sample');await settle();m.retry('sample');assert.equal(calls.length,1);   // pressed while the fetch is on its way
await fail(0);assert.equal(m.failed('sample'),true);
await tick(300);assert.equal(calls.length,2);   // not the 1 s pause: the press goes right after the failed fetch
await answer(1);assert.equal(m.failed('sample'),false);assert.equal(timers.size,0);
''')

    def test_a_loaded_feed_that_failed_to_refresh_retries_with_every_hub_event(self):
        self.js(self.FAIL + r'''
let p=m.sync('sample');await answer(0);await p;
for(let i=1;i<=4;i++){S.snap.timeline_rev.sample=1+i;m.sync('sample');await settle();assert.equal(calls.length,i+1);await fail(i);}
assert.equal(m.failed('sample'),true);assert.equal(timers.size,0);   // no pause and no timer: the next event retries
S.snap.timeline_rev.sample=6;m.sync('sample');await answer(5,data(6));assert.equal(m.failed('sample'),false);
''')

    def test_the_pause_timer_is_one_and_only_for_the_feed_on_screen(self):
        self.js(self.FAIL + r'''
m.sync('sample');await settle();S.snap.timeline_rev.sample=2;m.sync('sample');   // a hub event during the fetch
await fail(0);assert.equal(timers.size,1);   // only the pause: the event waits it out, no second timer beside it
await tick(300);assert.equal(calls.length,1);await tick(700);assert.equal(calls.length,2);
await fail(1);S.selected='other';await tick(1000);assert.equal(calls.length,2);assert.equal(timers.size,0);   // not on screen
S.selected='sample';m.sync('sample');await settle();assert.equal(calls.length,3);   // opened again: the pause is over
''')

    def test_back_to_the_tab_tries_at_once_and_keeps_the_pauses_the_network_starts_them_over(self):
        self.js(self.FAIL + r'''
m.sync('sample');await settle();await fail(0);await tick(1000);await fail(1);await tick(1000);await fail(2);   // next pause 2 s
m.retryFailed(false);await settle();assert.equal(calls.length,4);await fail(3);
assert.equal(m.nextTry('sample'),now+3000);   // the count went on: 1, 1, 2, then 3 s
m.retryFailed(false);m.retryFailed(false);await settle();assert.equal(calls.length,5);   // focus + visibilitychange: one fetch
await fail(4);m.retryFailed(true);await settle();assert.equal(calls.length,6);await fail(5);
assert.equal(m.nextTry('sample'),now+1000);   // the network is back: the pauses start over
''')
