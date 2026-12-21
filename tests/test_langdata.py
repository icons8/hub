"""Language data (core/langdata.py, i18n/data/*.json): the files load, every key the code names is there, a rule built
from no data matches nothing, the union over languages keeps order without repeats, and the earlier forms of the core's
texts never change (journals and state.json of every hub hold them)."""
import hashlib
import json
import os
import pathlib
import re
import unittest
from unittest import mock

from core import langdata

ROOT = pathlib.Path(__file__).resolve().parent.parent
# a call with literal names: legacy("key") or words|alt|merged("section", "key"); a name built in code (lessons) is not one
CALL = re.compile(r"langdata\.(legacy|words|alt|merged)\(\s*[\"']([a-z_]+)[\"'](?:\s*,\s*[\"']([a-z_]+)[\"'])?\s*\)")
# get(<lang literal or langdata.OLD>, "section", "key"[, default]): the default hides a missing key, so it is checked here
GET = re.compile(r"langdata\.get\(\s*(?:[\"']([a-z-]+)[\"']|langdata\.OLD)\s*,\s*[\"']([a-z_]+)[\"']\s*,\s*[\"']([a-z_]+)[\"']")
CODE = ("core", "modules", "hosts", "hooks", "bin", "platforms", "tools")

# sha256 of each earlier form as JSON (sort_keys): a new key adds its line, an existing one never changes — the code reads
# these texts back from old journals, so an edit is a loss of what every hub recorded
FROZEN = {
    "check_now": "cd40449099cc8888785dbbfa9d593f6e1cb2f52d4ada2156e64a5496b1c0bdfc",
    "decline_notice": "342fadbbe62ef185c0279c9023999118ed20ad31c271a0154edc0ef354af3394",
    "flake_line": "ce0a519357116179c46f0701b79b463b848e2a15ba1418b75dc0d11a7b87c88c",
    "flow_words": "564ffe97c69499afc897ca2300cea31d7c9d41ef72bf6bb89721c3670ec96ff9",
    "from": "2140ebc57dfddfc9f0dce6fc0bffcd746d8b01fbcb99b154cf4d2bb74f35a0a8",
    "fyi_for": "6f6228ed6f275f3234f0a2db244266ff710ac23f649da61a0e1216c2c8a8e04e",
    "from_named": "b430d862f0d2b694f52623e400ae3a151985d023bb01ee877ba6ab0dfef91c4d",
    "from_words": "d0f29577aeb968c688251fd985d3486be28e6355c1b7313407a6246efb83312e",
    "git_no_answer": "92e9c508dfc458122bfe8150a27bbcd5fa72b944808eea8d7b58e5e478c50172",
    "git_not_starting": "3dc35f4bf942d3eb463c6f153239400cdc70f94c7222827872ad342cb82f6686",
    "head_answer": "bfbbb83800f3fe576c221c2e735af44e4b6b79c9ca62cc13af8b59e100dfac61",
    "head_context": "81c7b999bd5194febfcd0ab36544abc72a98ebdcde02b782a6f7c2da627b46d4",
    "head_hub": "916874b0fc4be435df99fb77622cd5e5eba8069c591abbe6ddbbffcc7ee8ef89",
    "head_passed": "db7b20d46a11a4c97a835003097dd982e9f38161ec963830dde832d638e4dd3b",
    "head_task": "04a0f05d4623229b34d3a875b99ea85265b79ace3ba924b79b736269d62296f2",
    "head_voice": "558b9883b2836bb83ca7892387935fa12c887ea0b8d0e259b4915a8cf61f58b2",
    "head_words": "b272873d655b1139314eefb445fd73b8cd1144b21804d5826ee0bee80cf5c953",
    "hub_word": "29cbda41e06cdfeaeb0c74219b9f010daf5ac5f60a26f24e970773370fec7b9d",
    "job_line": "c83bfdbf78b0fa3b07eaeacf51ab25d968beffb02c8c96e4c4f96582f64ad567",
    "lang_codes": "fc343f858e182a9ee9d2e18f36fd6691718ae5a04ed05c221565392a8632233c",
    "lesson_hint": "52b0ce4f53c8ba63852d5d2a3091bb57ace24d7680e4e9a461650c9c0397aa5a",
    "mcp_refusals": "fc189142474a4b8c2b20dc9c3aa4fedbb940028756d612b9dc42c4be73181dab",
    "origin": "2c03d094cef603b1c91ac84a2a99895310a03b4282dc29bd189aa39fff9ae318",
    "plugright_unreadable": "58fe4917f948f898efcfd00b46dd850232caa19fe2cb0b954972b77b7c8d18e1",
    "post_by":"74b2ad3f1833bd8cd3fac317cece3c11481c341d6b803c97c7f20e4e7db90d24",
    "prefixes": "6091e72ea56dadb321caa14aa3c7fe0b9dd16f90860e01714f80e67efc1ffddb",
    "proof_root": "9ffb13275ec4d48add56d3cb5ec11820c0b82ada793ef25692a553aca9ead0f6",
    "quiet_sys": "541aedaed9b1380e4c4e9599b4e25b32398a6f2acfe83a19e4c4ee7915a615de",
    "record_task": "835ae65634a59d4384e422ceb227d1b9577c77a48164951ea47238dcf94c662f",
    "reply_head": "61aa34a7b8be70615f76681556e00f192be4903f700a5e575fb64db277b97913",
    "report_rule": "3c11619a888c2f814d4827659419a6d099c472bf3b508f0b5754085461106a5f",
    "restart_by": "94e2ceed51622fa390e68a7b8be4a6e23ce5296eb851595b2852fdf3dad9aae8",
    "schedule_handed": "4b1ad50cf506dcc78fd3e6198df71cbbd260e22cdf1d5d51e2a3608d4e93545a",
    "session_section": "1682cae12630d33de27ec86940528d4da3ec1a3089dedff8248af527e365331a",
    "wait": "de96e182f85a96a53d374038af602887319454944cbb136419e58285564508fa",
    "watch_session": "5c7a4e0c3252ca4e8c157883d1a33547359c2d3909c77f521628df3ee6db1056",
    "watch_state": "dbf841b33f7320918e76d692a24e031e316d497ea6420d43748f1b99450714b7",
    "who": "ea544a7c25bf952153aae10bcdf1f245462372532d3f612ace757cfc6d4b37bb",
    "yes_note": "c0a1f168285b4a4e143c39587de057b74ed1b4de7dd456b536c24ec23769824b",
    "dismissed": "6852e5820b4f12c4441fac339865187acc405345fa355f8e346df3fb3534be8e",
    "more_context": "35d4cb11e7c7759336fe977f1638afa4fe4390ded1e623f6aeaa07bca8d7c025",
    "nothing": "99f86efe1bd92779b83514a8b30544ce161eec8f4d37fb69f488b7a75802733a",
    "owner_denied": "75bdf70f6e99968f7c55e03edab21f1d3b04f111e2a4c4228f49c2b36f1ed418",
    "solo_auto": "eb0c278e1505de3d06576e3b342f6dcbacc5a557c8ee97db7fccd9f11e3e60bb",
    "task_record": "88078fafb42def45c7e09561862d75183269350310caf433ebfc810e45b4d26d",
    "package_chrome": "d84bea84814418ad433506fcaf93f9a069a2a3582ce4b94c55f21683c88f3014",
    "pool_golden": "219a2dc08ca700f622159ef074e3bf3aa428443d8b23ef05f90be1729f15449a",
}
# the same for every other value of every file (<lang>.<section>.<key>): what the core recognises in the owner's and the
# sessions' words. The tests take their Russian from this data, so a word dropped from it would fail nothing else: here
# an edit is red until its hash is updated on purpose
RECOGNISED = {
    # Journal recognisers and their independently recorded Russian language samples.
    "ru.receipt_language.receipt": "e4e182d740ff58c9ddcadab38d4f5181e917914d842ba50918bb2375f97250f0",
    "ru.receipt_language.subject": "4bc7d56123e0a7adb32ef0aaf88d86fbdaad9697a89a00e89cb3cdf54832dabc",
    "ru.receipt_language.topic": "cd635f8c96914a3a193bd113dd63c46abf0930be0d37516c05fa8d33549deb82",
    "ru.receipt_language.wait": "c8c5c7881a9d7ff22e90574b4b258be7ca8b87f33ab3cca12bf040796758ae02",
    "ru.report_examples.caveats": "5b53d67b771100d5ab3de100b04bd2345ff771c7168262afcce616565a1590e3",
    "ru.report_examples.checks": "267ea8cbb67843e6d22b785d6f5f46338d647b0e4834c80c630da01aaf5a2a45",
    "ru.report_examples.details": "64a91fbd90b6529c8f62dd1c36c0353d895fbd64db015841b9b7ce12ade47a89",
    "ru.report_examples.disposition": "b2a19fccb00c856670ba02c2baddd1a7290a935e1a8e6dd43d109cd74e40e244",
    "ru.report_examples.limits": "6eb4e628a16c87b44e15e4dd38fd0f65417bdd464975a491c8c1c2ef7a11145f",
    "ru.report_examples.orders": "a565672c013756137d23ac9581f4548d3843007cdb4f28f6d51604453ddd1af5",
    "ru.report_examples.qualifications": "137b87c8562a974346accb95fab9f327805f28ee0866c1f692dcca00f1b511ce",
    "ru.report_examples.receipts": "2b58d6d00e297565dc910cf6064103b12c1c97b5e34185766131025c22f82401",
    "ru.report_examples.requests": "415c645413c7164c3dc6572c56b4da14f6d378c157593f841b29a8a6558c79d8",
    "ru.report_examples.reviews": "50c4c04b2f77f09a12e102e015ea781a8f5e8f5667430fc5aa7dace0f72c1e8f",
    "ru.report_examples.summaries": "c5ef3b3fb16215e7fae4347f4c593cfc90d91ad7eeb3506c99098ddbed64bf1b",
    "ru.report_language.actions": "3eee1bbe86b1da314356e21ed9707f0c37ea1f4de9224c3af3b683da6f6057ac",
    "ru.report_language.assigned": "f554f486f14479869e599ce002516f17fb25ade8ad3fed3eaebf601916ac4815",
    "ru.report_language.bound": "845738f87feec3efae83263363797f97924b85f22fc24df4de59dccd7af2f0cd",
    "ru.report_language.cancelled": "5f83ba9192745f155a47466c52906719cb0ef6d573558bde9590dbb9752f1a89",
    "ru.report_language.cannot": "102857d70135f609eea07da2e68c2fa7d20ffb3a3cd81c493112555b95d84820",
    "ru.report_language.cell": "78cfb159b44ad8389ed5a89df57dd2ab31368a063b0899a9d2ab30d4f735eafe",
    "ru.report_language.change": "756eb21e645d33b195069bd967d0d6cfe5aea0305d3b07c9bde8c811512b3fff",
    "ru.report_language.change_result": "efa014a400b5f1be455e9cb54f007f8a15527943f411c054d9bd4e65326914f6",
    "ru.report_language.checks": "96fe46d813452143f35336c0744494cfa4f1d9a235d4f1009c3fdb80c15f3635",
    "ru.report_language.checks_passed": "1177ff920682893757983dbc21b702069576a7301a6adb01a9531e28aac4c4f4",
    "ru.report_language.conjunction": "dcf3b793bf6f4a8f30334dc4f09959f501e82eeb061f767ac2cf57068b4a1e52",
    "ru.report_language.count": "c33a47d71d7f0e88c4f0235165ad25f1704a1f5edabb2b60557bc0ecb9c019f1",
    "ru.report_language.day": "05c49227385e4619f67b9017a763114d55e681d52db4f4c3a89e2d581b630e99",
    "ru.report_language.denial": "b9ffeee6cd65c728d2840642db9085c781b476273f80c01607f4b5b4acda6b7d",
    "ru.report_language.disposition": "00a3f0790a34070533498c360d6e1057b46486d5fbaf80031c840568f06c4757",
    "ru.report_language.duration_change": "07689be26955333ece7af0d3e3fa6bcdec17b692cf82abacd2ffb0ca89b2f808",
    "ru.report_language.failure": "4ec835de642dcac8ea58527edefda68475d3ceba1a674a3e91f6e1c000c1d626",
    "ru.report_language.failure_mark": "457a6727d395e19442b113699dda93a4b4c5aad0eda609d1d779dc03f057ff60",
    "ru.report_language.field_change": "b96de1fc76c062f45f0ca9348df0ca7f38d2b4787a12fc3765c983a3ecce4dc7",
    "ru.report_language.fields_result": "8188f8663bc3105343a226228d41f57250b93f243f35e30fd4d41d68921f111e",
    "ru.report_language.file_error": "d51f7ad65e775bb68c6c019510de4aeac4b6816124650cc077672adc9577a619",
    "ru.report_language.forbidden_end": "1cee0d49e5437c15aa9ff4725d5e85b49a8b4808857c962d5b3981504cd6894b",
    "ru.report_language.grant": "854c76202d320f873e5f42417d642270bcf43483691c12cdf00e8916a3596916",
    "ru.report_language.hour": "3d7c69d855917553db254eaffb6b86aae13823a83730877e91e1b505c22d667d",
    "ru.report_language.hypothetical": "e9c7126442eb5da6d3c4462d9281fcf005e812336181886f792254aeec1457ae",
    "ru.report_language.important": "9f6d0e8781592d185b5101aca8947b96c434ec5b29bb05ab449ca960763c6140",
    "ru.report_language.incomplete": "68d45e3e2388fa5dc145b47fcabe334d7b3d8672e1a00ffbe95c73dc766a2d0b",
    "ru.report_language.lessons": "8d5ffca640af7c378d73dee87c04af0fa55c26cf1c909f7b784e0b20a0ec0a87",
    "ru.report_language.limit_row": "1e3816c652de21f3a4e465c0d9db284adf001ec449833ecab305e14cbc7db239",
    "ru.report_language.metric": "1654de865946f0c4c5bb2ec6129a3479d22cbe008c05f7066495f71f984de256",
    "ru.report_language.minute": "c6e8ac0d92e64550afb6511dae850b31882f9966d64dff0d353c5244fc0f8406",
    "ru.report_language.not": "90a8e2dba8cb2361f2cdd632b1d78783586f035d194b690af932371991fd1f22",
    "ru.report_language.not_done": "dc8d4f7a23b048b7ac5732f4b846a213d56c691964fde50218a19c03ad593c01",
    "ru.report_language.numbers": "792d7b4cba8b19168e8f446f6920a1636bd08962688a4a0fd0c62e2bbaed702a",
    "ru.report_language.orders": "73a3f31f286021da5db85bd82ba58d5e95b61de6d95b3fbd15f418f59482e164",
    "ru.report_language.passed": "eb14637ddcab07de2960e237e7948ae6859cc27c0acbe235fa4c6cb6fb142ac5",
    "ru.report_language.path_change": "1b7758c744518e4b06849bb67c11745c5e8713a30b3af73ffb6eb190811dfe62",
    "ru.report_language.pending": "f3ce719e2aad9762afdd45d98fcc523337bd1afbe5c18a9bec791d5902005fd3",
    "ru.report_language.permit": "f2a6b1c9a5967c63fa82b467a7520329e78b4f0ae58be18ff6c9af7d9b90130e",
    "ru.report_language.qa_request": "bd201b265cc1a636537dff67855dfe5b6c9fdba987919c04ca1699f068ca7fe9",
    "ru.report_language.qualification": "4d993122622f28a0e1c457bb5400db837966d10be30a4e315bc7e126fbb1ec01",
    "ru.report_language.receipt": "9c4b6ace2101e2e7c23bad668d8b7d4b56cadd9453cb567098ada38e6f803e1c",
    "ru.report_language.receipt_field": "5ba68d376122f4e58321f38a2cbff5afaa9105783461ae7c831c91d377e10b89",
    "ru.report_language.restriction": "68496c36a2836b2618f3b648c3b52f21d4961f04612bc068a4ba4a553e20a7f0",
    "ru.report_language.review": "8f7c90321157fd5411e94dab040308f51880e3d3ead5b238fa37725998070c74",
    "ru.report_language.review_label": "5f9a89b234a032eb3c4ae5a60ef61ec4bf349021d1d1759657fa4ffc05c7ee31",
    "ru.report_language.review_value": "cf4cc76c62cbfc2703e5f7627eb18a12cefc773918cd28b67cc05c9ec47fad29",
    "ru.report_language.second": "d1fa5fc3ea5b11eaa5f86bdb037376f2733eda1c62cae47925171c8f2dc05d42",
    "ru.report_language.separate": "42113d4d18e6a6adec54a576b8b9e3f17609510b4bdbbf25e24f12eab913f38f",
    "ru.report_language.setting": "869c09a79925f27996ef8e414b7d2820413987474b477bf7a0789bdff7fe51b4",
    "ru.report_language.status": "89f1887cad8746bdd172f11cf7d452b02de8de0f0f8d5f6cd73c845b70811cbe",
    "ru.report_language.uncertain": "858c60cfb64f17dfa6ab0d8bd5e40d58e9ba1fd687a162118ee235f4bac12ce5",
    "ru.report_language.unit": "fc44fec56a6ef5215df9bcb492dfa00d782b898d757480be60219074b5d7a9f6",
    "ru.report_language.unresolved": "64bdc1a46570ae100972fd1859bfc0d0ab142d21fc5b7549d5b70f17c41a3a60",
    "ru.report_language.worker_restriction": "f88cdabbf289aeee3c635a62d6a17de046612e4441da46f952e6a67ee02546aa",
    "ru.words.task_ack": "57200fdaacc03c746beab48bd9ecd71532a8e411524b0245215d49edaaac0dee",
    "ru.comms.followup": "940aff8811c7f664fd9e438de7d2dd294717245200b715214cd86ef85b193f72",
    "ru.letters.fold": "44e9cf343daa66ac480517954ee250b77953b813e9226ab56d76a6dc0fa7610f",
    "ru.letters.own": "0d33dbe1eba51a9034683760fd6551743c70898971fe8fc2c12e9568e7cfe103",
    "ru.letters.own_not_south": "4500c4712912e18458e7e1c251e37aafe8fbb015e3a967808d04b25da34f33c1",
    "ru.letters.south": "139c6c2f56231b4fef195b6f6301a39f624c55ec408d00a0704857070b252836",
    "ru.keyboard.keys": "9c2161f95b1f16332eff50aa1f57f11d6736964d10e86009ec87b7e56b90ec49",
    "ru.letters.south_hard_sign": "690f459a30b94f300fe5a9b35abb995cd581a978ba1bad379c6bd7b09a58cf11",
    "ru.runner.lines": "9ed92abcfa8c35dbe3217267e317f728521a2e19c3564dbc3aeaf293ed369f3a",
    "ru.self_name.name": "6d5ee05ec656b8bf8a94af00d48cd39ea588dfdf97852042c5d8ebcc5414f0d3",
    "ru.translit.latin": "803422e3e8a755fd1cf1e5b53808407477a41c5e15efcf3e0174a4ae1ecfb04c",
    "ru.watch.doubt": "72e16fae2d3ff47ab69bf23cfa673f8b3bf2e3df706dc08529972f86d8549bc7",
    "ru.watch.hub_order": "c5bb887a64e65fcf8b7825810f27241a0d19d7004774285a9677db3af1d07161",
    "ru.watch.hub_service": "45d7094eaf00ca153a3295e7b9a911a4e91551b4f45083fa13343aa36f9985e3",
    "ru.watch.promise_if": "0fd5094654b0e638eb8750eb659d6bc8a5e28f4a5fc78b74a0308549320aec57",
    "ru.watch.promise_next": "17a144d4f8321825694a6059f7a77968f3defaac160a13b3f7f5cece76880f21",
    "ru.watch.promise_relay": "abe32204b587ca9e99cd258b7e1d6cdaea9a0d59b979c710ca3fdaafc9e32d84",
    "ru.watch.promise_verbs": "1963ddebbec0c25127adbf4b992054d4f2fd07ae83db18ef891aedf3da81963d",
    "ru.watch.recheck": "7d1728636c88cf932225b9532c1666ec0571fb8cdac128403092edb3c6a6dc72",
    "ru.watch.status_q": "4d5b886e049319be9d692e75d404184c62077dd2a9aac83da59f7ec34da27288",
    "ru.watch.surrender": "ecfb9844fae7b6a43aeab41132fa5b13b69711287a4e9b66919e0eb691532bf4",
    "ru.words.fyi_ack": "34d753d90b89f4a985dce746fe2a9de6dcfd1134b8e27874482ed0100a8b69f7",
    "ru.words.gate": "964e4ae2a5e0518f03951fb5e1b475cd6bdec91ef1f57486e211796e7f7b984b",
    "ru.words.hub": "dfd197379ef6686e58d833c0e7c18b166ed9dd31c4df0dcb3b500b22c29c6f5a",
    "ru.words.lessons_but": "0a3fbc1c1c4410191c9710b3679c29ac0db705b194f543be113b36e3c70fa9a2",
    "ru.words.lessons_for": "268340f0ef07a6e0673b7c9beff81e2e00bd1cdafa336233ba1c7042f1afba24",
    "ru.words.lessons_genitive": "0699dccd13897968c89faf55e8ae19061616a2c11c822202506a2ff4899d928e",
    "ru.words.lessons_head": "e9baae4e58fe34daf3183afebb7dd9c410c5eee7cecb7fadeaa960b8a8184d92",
    "ru.words.lessons_no": "b9f548e427617d728a67f4556fb192396fbb2d86094dc5f3948ac8211ef9218c",
    "ru.words.lessons_none": "c733114755abb32faf33a3844fa74d24b88b7d0a4c9cb798d71a5f5caadb2e9c",
    "ru.words.lessons_none_claude": "7d96e8ad0641979a1ef8f14b851f84f07eaa66138191407a4eb5bf1fe166f2b0",
    "ru.words.lessons_word": "3b2062fc3de88934c1a6d2234ce947a86fa8a3cb8698af9b8e2bd9e1afa7013c",
    "ru.words.no_data": "af1fdd5ad0933d26277a7c0a862dba0fc0bb221ba3b44eac575d53c211e80c65",
    # the words about tools near an entry's name: the hub's advice (core/toolsuggest.py, tests/test_toolsuggest.py)
    "ru.words.tool_words": "fed407e1540e756a10dc97895f06d3fcdd389f32363f136268e90027421d8632",
    "ru.words.people_stems": "184d6d6afcdf7266cbd22056e502ecd97912515a14d1d3df82f199aa9c10b540",
    "ru.words.recap_examples": "233c15201a1b2eb46bc6e8f893b75d44024102d6c22a77723be4274287378985",
    "ru.words.recommended": "a6ed4bb06b3118dab64b9de1771c80193f95cdb0582155659db56a33c3d329e8",
    "ru.words.topic_generic": "f375f93044e891988b111af14d85ac9e4b49a17861f8a009ae594fa8bda7722a",
    "ru.words.topic_label": "37e4f5d6e8de1c04635962dd7b2e15371ebb229b86df7a0809f07208d5dc40af",
    "ru.words.yes": "96e169334bb5796f47efd2441a68d9c1852bd1c5a01e95ccb69a7cdf6a87a1f9",
    "uk.words.people_stems": "1ef2a681430d9ae58299c61ed1588abaa3006b5d1021b1c71f8eed02219edb77",
    "uk.words.tool_words": "f1fbcb196c43a3b17c0938fdea98f1ea43ca32793da7da71a2539716155780ec",
    "uk.words.gate": "d1aec5ea8c1bdde8279ff02c884ac1e33427f0466768add67ab8350e63f6ea7b",
    "uk.letters.own": "2eb789e987d2fad5fd3a907c8c277c21b0cbda50c01bfa2773ffe8be934ce6df",
    "uk.self_name.name": "612d9ef2fb363823bfe553311d933c1115ed2902be1610a0c6f9e7909a659d29",
    "ru.secrets.labels": "4a54e59d56c171ee73610567a114875f047243d7ac595e82a719f28ec41c702f",
    "uk.secrets.labels": "cfbb29d6f48f1fd6bdc256855a66e5532b9e7c5be4a600ce5eec5290ba5d6d98",
    "de.secrets.labels": "aab149fb6efa92aa0f4a867d7c9dba5e0cde319bd0ba0ca2d9f6257da5ab4edd",
    "es.secrets.labels": "42d7b85c29e9c9b0a4b88fdeccdb2c542be038b0e9a9411bd4da34b4ea585bea",
    "fr.secrets.labels": "160f529f717e93ac37317aa24fa6168be53bab700969de7e5dc947b846890b35",
    "pt-BR.secrets.labels": "404b795f691dc3fe02208e1df5bbe6dcafeff0410b5237e91cf1762b205bd5d4",
    "tr.secrets.labels": "a0227e85efd8a2a0015565f9fe7ab48b5819cc0baf7900c37dc37ea1e5ca9025",
    "ar.secrets.labels": "c57ceeb06d8e55425959120a6455e76c05c49b0d63421010562e6381373967de",
    "hi.secrets.labels": "a4328a7b59d9aa3175720797427db7a3e22a27d0a2a7d372a4c6cb52605581f7",
    "ja.secrets.labels": "3baef7826692a11338ec31ab2418b9af3f586d6ad84ef2e8ce6c0a4e14016bb9",
    "ko.secrets.labels": "8bdd1bbbca9a4aa39750d18c369b89337dac3e3311ed7a8dcc0c8e51e19fd4f2",
    "zh-CN.secrets.labels": "3f5ddd2170b11647936cc6be3419b16f5ffd4687e4f71ff8c5b52ce698147c50",
}


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _code_calls():
    for top in CODE:
        for path in (ROOT / top).rglob("*"):
            if path.is_file() and (path.suffix == ".py" or path.parent.name == "bin"):
                text = path.read_text(encoding="utf-8", errors="replace")
                for m in CALL.finditer(text):
                    yield path.relative_to(ROOT).as_posix(), m.groups()


class Files(unittest.TestCase):
    def test_every_language_file_loads_as_sections(self):
        for lang in langdata.LANGS:
            with self.subTest(lang=lang):
                data = langdata.load(lang)
                for section, part in data.items():
                    if not section.startswith("_"):
                        self.assertIsInstance(part, dict, section)

    def test_only_the_old_language_has_earlier_forms(self):
        for lang in langdata.LANGS:
            self.assertEqual("legacy" in langdata.load(lang), lang == langdata.OLD, lang)

    def test_every_key_the_code_names_is_in_the_data(self):
        seen = 0
        for path, (fn, a, b) in _code_calls():
            seen += 1
            with self.subTest(path=path, call=(fn, a, b)):
                if fn == "legacy":
                    self.assertIn(a, langdata.load(langdata.OLD)["legacy"])
                elif b:
                    self.assertTrue(any(langdata.get(lang, a, b) is not None for lang in langdata.LANGS), (a, b))
        self.assertGreater(seen, 40)
        gets = 0
        for top in CODE:
            for path in (ROOT / top).rglob("*.py"):
                for lang, section, key in GET.findall(path.read_text(encoding="utf-8", errors="replace")):
                    gets += 1
                    with self.subTest(path=path.name, get=(lang, section, key)):
                        self.assertIsNotNone(langdata.get(lang or langdata.OLD, section, key), (lang, section, key))
        self.assertTrue(gets)   # the pattern still finds the calls
        for k in ("head", "none", "none_claude", "word", "but", "no"):   # core/lessons.py builds these names
            self.assertTrue(langdata.words("words", "lessons_" + k), k)

    def test_every_regex_fragment_compiles_alone(self):
        for section in ("watch",):
            for lang in langdata.LANGS:
                for key, value in (langdata.load(lang).get(section) or {}).items():
                    with self.subTest(lang=lang, key=key):
                        re.compile(value)
        for lang in langdata.LANGS:   # tools/private_check.py builds its regex from these pairs
            for pair in (langdata.load(lang).get("runner") or {}).get("lines", []):
                with self.subTest(lang=lang, runner=pair):
                    self.assertTrue(isinstance(pair, list) and len(pair) == 2 and all(isinstance(w, str) and w for w in pair))
        for lang in langdata.LANGS:   # tools/comms_stats.py reads its follow-up phrases with the stdlib
            for value in (langdata.load(lang).get("comms") or {}).get("followup", []):
                with self.subTest(lang=lang, followup=value):
                    re.compile(value)
        for key in ("lessons_head", "lessons_none", "lessons_none_claude", "lessons_word", "lessons_but", "lessons_no",
                    "topic_label", "recommended", "no_data"):
            re.compile(langdata.alt("words", key))

    def test_the_keyboard_layouts_are_whole_and_one_letter_per_key(self):
        # the page's list search reads a query typed in the wrong layout through them (GET /api/keyboards, names.js)
        got = langdata.keyboards()
        self.assertEqual(set(got), {lang for lang in langdata.LANGS if "keyboard" in langdata.load(lang)})
        self.assertIn("ru", got)
        for lang, keys in got.items():
            with self.subTest(lang=lang):
                self.assertEqual(keys, langdata.get(lang, "keyboard", "keys"), "a pair the page would not get")
                self.assertEqual(set(keys), set("qwertyuiop[]asdfghjkl;'zxcvbnm,.`"))

    def test_a_broken_keyboard_layout_is_left_out(self):
        two = {"q": "\u0439", "w": "\u0439"}   # one letter on two keys: which key was meant is unknown
        data = {"ru": {"keyboard": {"keys": two}}, "uk": {"keyboard": {"keys": {"q": "qq", "w": "w", "e": "\u0443"}}},
                **{lang: {} for lang in langdata.LANGS if lang not in ("ru", "uk")}}
        with mock.patch.dict(langdata._cache, data, clear=True):
            self.assertEqual(langdata.keyboards(), {"uk": {"e": "\u0443"}})

    def test_the_files_are_utf8_without_a_bom(self):
        for lang in langdata.LANGS:
            raw = (ROOT / "i18n" / "data" / f"{lang}.json").read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), lang)
            json.loads(raw.decode("utf-8"))

    def test_earlier_forms_do_not_change(self):
        old = langdata.load(langdata.OLD)["legacy"]
        for key, digest in FROZEN.items():
            with self.subTest(key=key):
                self.assertEqual(_hash(old[key]), digest)
        self.assertEqual(sorted(FROZEN), sorted(old), "a new earlier form: add its hash to FROZEN")

    def test_recognised_words_change_only_on_purpose(self):
        got = {f"{lang}.{s}.{k}": _hash(v) for lang in langdata.LANGS for s, part in langdata.load(lang).items()
               if not s.startswith("_") and s != "legacy" for k, v in part.items()}
        self.assertEqual(got, RECOGNISED, "a recognised word changed: its rule's tests, then the hash in RECOGNISED")


class Union(unittest.TestCase):
    def setUp(self):
        folds = mock.patch.dict(langdata._folds, {}, clear=True)   # the fold pairs are read once: per fake data
        folds.start()
        self.addCleanup(folds.stop)

    def fake(self, data):
        return mock.patch.dict(langdata._cache, data, clear=True)

    def test_values_are_copies(self):
        langdata.legacy("quiet_sys").append("x")
        langdata.get("ru", "words", "yes").append("x")
        self.assertNotIn("x", langdata.legacy("quiet_sys"))
        self.assertNotIn("x", langdata.get("ru", "words", "yes"))

    def test_fold_of_one_language(self):
        with self.fake({"ru": {"letters": {"fold": [["x", "y"]]}}, "uk": {"letters": {"fold": [["q", "w"]]}}}):
            self.assertEqual(langdata.fold("xq", "ru"), "yq")

    def test_words_join_languages_in_order_without_repeats(self):
        with self.fake({"ru": {"words": {"yes": ["a", "b"]}}, "uk": {"words": {"yes": ["b", "c"]}}}):
            self.assertEqual(langdata.words("words", "yes"), ["a", "b", "c"])
            self.assertEqual(langdata.alt("words", "yes"), "a|b|c")

    def test_a_string_value_is_one_item_and_no_value_is_nothing(self):
        with self.fake({"ru": {"words": {"x": "a|b"}}, "uk": {}}):
            self.assertEqual(langdata.words("words", "x"), ["a|b"])
            self.assertEqual(langdata.words("words", "missing"), [])
            self.assertEqual(langdata.words("missing", "x"), [])

    def test_an_alternation_of_nothing_matches_nothing(self):
        with self.fake({"ru": {}, "uk": {}}):
            rule = re.compile(langdata.alt("words", "missing"))
        for text in ("", "x", "any text at all"):
            self.assertIsNone(rule.search(text))

    def test_dicts_merge_the_earlier_language_first(self):
        with self.fake({"ru": {"translit": {"latin": {"a": "1", "b": "2"}}}, "uk": {"translit": {"latin": {"b": "9", "c": "3"}}}}):
            self.assertEqual(langdata.merged("translit", "latin"), {"a": "1", "b": "2", "c": "3"})

    def test_fold_applies_every_pair(self):
        with self.fake({"ru": {"letters": {"fold": [["x", "y"]]}}, "uk": {"letters": {"fold": [["q", "w"]]}}}):
            self.assertEqual(langdata.fold("xq-xq"), "yw-yw")

    def test_a_missing_file_or_earlier_form_fails_loudly(self):
        with self.fake({}), mock.patch.object(langdata, "ROOT", os.path.join(str(ROOT), "no-such-folder")):
            with self.assertRaises(OSError):
                langdata.load("ru")
        with self.fake({"ru": {"legacy": {}}}):
            with self.assertRaises(KeyError):
                langdata.legacy("origin")


if __name__ == "__main__":
    unittest.main()
