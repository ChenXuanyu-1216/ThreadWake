"""English for the messages the bundled engine writes in Chinese, applied where its text reaches the app.

Each template is an engine message with its filled-in parts marked, written from the engine's source. A template
applies to a whole message only, never to a fragment, so agent text is left as it was written unless it is exactly an
engine message. Each filled-in part is translated the same way, which covers messages built from others.

Parts are marked in three ways:
  {}    a value: it must have no Chinese, or be an engine message itself. Agent sentences that happen to fit a
        template's shape ("函数缺少 return") are left alone this way.
  {*}   free text the engine passes on, such as an error, a path or a value from the owner's rules: anything goes.
  「{}」 a name in the engine's quotation marks: anything goes, as for {*}.
A template with fewer than two Chinese characters of its own, or one marked for use inside other templates only, never
applies to a whole field: it is a label or a fragment.
"""
from contextvars import ContextVar
from functools import lru_cache
import re

from .titles import UNREADABLE_RECEIPT, card_title

# The bundled engine emits Simplified Chinese. CLI and existing API clients use English.
native_messages = ContextVar("native_messages", default=False)

HAN = re.compile(r"[\u4e00-\u9fff]")
VALUE, FREE = "value", "free"
TOP, ANY = -1, -2  # where a text is translated: a whole field, or anywhere (only for checking the table)

# (Chinese template, English template[, the templates it may appear inside]). English uses {} in the order of the
# Chinese parts, or {0} {1} ... when English puts them in another order; literal braces are doubled.
TABLE = [
    # Runs and their errors: kernel/decide.ts, worker/*, plugins/*
    ("Codex 没跑完这一轮", "Codex didn't finish this run"),
    ("Codex 没有完成并留下实际结果", "Codex didn't finish or leave a result"),
    ("Codex 没有登录或用不了：运行 codex login（{*}）", "Codex isn't signed in or can't be used: run codex login ({})"),
    ("Claude Code 没有登录：运行 claude auth login", "Claude Code isn't signed in: run claude auth login"),
    ("Claude Code 用不了：{*}", "Claude Code can't be used: {}"),
    ("退出码 {}：{*}", "Exit code {}: {}"),
    ("没留下原因", "No reason given"),
    ("没说原因", "No reason given"),
    ("没留下结果", "Left no result"),
    ("它什么也没给", "It gave nothing"),
    ("没跑成", "Didn't complete"),
    ("没事可做", "Nothing to do"),
    ("已停止", "Stopped"),
    ("超过 {} 分钟还没结束，已停止", "Still running after {} minutes, so it was stopped"),
    ("在 {*} 启动不了：这个目录不存在", "Can't start in {}: the folder doesn't exist"),
    ("找不到 {*}：先装好并登录", "Can't find {}: install it and sign in first"),
    ("读不懂这个 Agent 的输出：{*}", "Couldn't read this agent's output: {}"),
    ("「{}」的回执读不懂", "Couldn't read the receipt from “{}”"),
    ("这一轮按第一行算结束了，但它要中台做的事没有生效（{*}）。原文在 {*}，留 {} 天。",
     "This run ended by its first line, but what it asked the hub to do didn't take effect ({}). "
     "The original is in {}, kept for {} days."),
    ("停止信号发出后没能确认进程组已结束：这一轮按没跑成记，不再重试，进程可能还在。",
     "After the stop signal, the process group couldn't be confirmed as ended. The run counts as not completed and "
     "won't be retried; the process may still be running."),
    ("命令行太长：约 {} 个字符，Windows 最多 32767。把规则里长的说明写进 Skill，提示词里只留一句加载它。",
     "The command line is too long: about {} characters, and Windows allows at most 32767. Put the rule's long "
     "instructions in a Skill and leave one sentence in the prompt that loads it."),
    ("{} 连不上中台已经 {} 分钟了，派给它的活暂时没人接；它还在一直重试。",
     "{} hasn't been able to reach the hub for {} minutes, so work sent to it waits with no one to take it. "
     "It keeps retrying."),
    ("{*}（完整原因：agent-autoloop why {}）", "{} (full reason: agent-autoloop why {})"),
    ("连续 {} 次没跑成，不再自动重试", "Didn't complete {} times in a row; no more automatic retries"),
    ("连续 {} 次自动处理没跑完（卡在：{*}），不再自动重试。解决后重新触发这件事，它会从头开始。",
     "Automatic handling didn't finish {} times in a row (stuck on: {}), so there are no more automatic retries. "
     "Once it's fixed, trigger it again and it starts from the beginning."),
    ("连续 3 次自动处理没跑完（卡在：{*}），{} 会自动再试。",
     "Automatic handling didn't finish 3 times in a row (stuck on: {}). It tries again at {}."),
    ("没跑成的一轮只能发通知", "A run that didn't complete can only send notices"),
    ("交给 {} 后超过 5 分钟没有回音，不确定做没做完；后续新任务照常处理。",
     "No word from {} for more than 5 minutes after it was handed over, so it's unclear whether it finished. "
     "New work carries on as usual."),
    ("规则「{}」不在了，不再派发", "Rule “{}” no longer exists, so it won't be dispatched"),
    ("规则「{}」不在了（删掉或改名了），{}不再派发。还要做的话重新触发这件事。",
     "Rule “{}” no longer exists (it was deleted or renamed), so {} won't be dispatched. "
     "To do it anyway, trigger it again."),
    ("排着的这一轮", "the queued run"),
    ("到期的复查「{}」", "the follow-up check “{}”"),
    ("第 {} 轮", "Run {}"),
    ("{} 手动运行", "Run by hand by {}"),
    # The engine's own cards: kernel/decide.ts
    ("事件循环已停止", "Event loop stopped"),
    ("同一条处理链已超过 {} 层，后续事件已记录，没有继续派发。",
     "This chain of handling went more than {} levels deep. Later events were recorded but not dispatched."),
    ("接单程序没连上", "Worker not connected"),
    ("{} 一直没连上中台，有 {} 件任务等了 {} 分钟没人接",
     "{} has never connected to the hub, and {} tasks have waited {} minutes with no one to take them"),
    ("{} 已经 {} 分钟没连上中台，有 {} 件任务在排队或在跑",
     "{} hasn't been connected to the hub for {} minutes, and {} tasks are queued or running"),
    ("{}（请看一眼那台电脑{}）。", "{}. Please check that computer: {}"),
    ("有没有开机联网", "is it switched on and online?"),
    ("是不是关机、休眠或断网了", "is it shut down, asleep or offline?"),
    ("Agent 用量到上限", "Agent usage limit reached"),
    ("有 Agent 用量到上限了，{} 前不再派活给仍受限的 Agent。排着的和这期间新来的活都留着，到时自动接着做。"
     "运行 agent-autoloop status 可以查看当前受限项；想提前试，手动运行一条用到受限 Agent 的规则（agent-autoloop run），"
     "跑通就接着给它派活。",
     "An agent reached its usage limit. Until {}, no work goes to agents that are still limited. Queued work and "
     "anything new in the meantime is kept and carries on automatically then. Run agent-autoloop status to see what "
     "is limited. To try earlier, run a rule that uses the limited agent by hand (agent-autoloop run); if it gets "
     "through, work goes to it again."),
    ("rules.json 写错了，还在用旧规则", "rules.json has a mistake, so the old rules are still in use"),
    # How the engine closed a card
    ("已处理", "Acknowledged"),
    ("改好了", "Fixed"),
    ("后来跑成了", "Completed on a later try"),
    ("结果回来了", "The result came back"),
    ("连上了", "Connected again"),
    ("恢复了", "Available again"),
    ("提前恢复了", "Available again early"),
    ("恢复时间推后了", "Reset time pushed back"),
    ("不在本轮核对范围", "Not among the cards this run checks"),
    ("链接", "Link"),
    # Schedules: kernel/cron.ts
    ("每天 {}", "Every day at {}"),
    ("每周{*} {}", "Every {} at {}"),
    ("工作日 {}", "Weekdays at {}"),
    ("每月 {} 日 {}", "Monthly on day {} at {}"),
    ("日", "Sunday", "每周{*} {}"),
    ("一", "Monday", "每周{*} {}"),
    ("二", "Tuesday", "每周{*} {}"),
    ("三", "Wednesday", "每周{*} {}"),
    ("四", "Thursday", "每周{*} {}"),
    ("五", "Friday", "每周{*} {}"),
    ("六", "Saturday", "每周{*} {}"),
    ("定时", "Schedule"),
    # Answering, stopping, pausing and running: kernel/decide.ts, kernel/http.ts, kernel/store.ts
    ("没有这张卡片", "No such card"),
    ("这个人不能回答这张卡片", "This person can't answer this card"),
    ("不是发出去的那条消息", "Not the message that was sent"),
    ("回答人最多 {} 字", "The answerer's name can be at most {} characters"),
    ("消息编号最多 {} 字", "The message ID can be at most {} characters"),
    ("{}要是文字", "{} must be text"),
    ("{}最多 {} 字", "{} can be at most {} characters"),
    ("处理说明", "The note", "{}要是文字", "{}最多 {} 字"),
    ("回答", "The answer", "{}要是文字", "{}最多 {} 字"),
    ("没有这个选项", "No such option"),
    ("这张卡片没有交给这个通道", "This card wasn't sent to this channel"),
    ("没有这一轮", "No such run"),
    ("这一轮已经结束了", "This run has already ended"),
    ("这件活不归这个令牌", "This job doesn't belong to this token"),
    ("这一次执行已经交过不一样的结果", "This execution already handed in a different result"),
    ("规则「{}」没有写可以发 {}", "Rule “{}” doesn't allow sending {}"),
    ("没有这条规则：{*}", "No such rule: {}"),
    ("「{}」是在别处跑的定时任务，中台不启动它，也就停不了、跑不了",
     "“{}” is a scheduled task that runs elsewhere. The hub doesn't start it, so it can't pause or run it"),
    ("「{}」是定时规则，暂停时到点不跑、不记事件，没有可补跑的；要补一轮用 run",
     "“{}” is a scheduled rule. While paused it doesn't run and records no events, so there is nothing to catch up "
     "on. To make up a run, use run"),
    ("规则「{}」暂停中，先恢复再补跑", "Rule “{}” is paused. Resume it before catching up"),
    ("规则「{}」暂停中，先恢复再手动运行", "Rule “{}” is paused. Resume it before running it by hand"),
    ("暂停原因要是 {} 字以内的文字", "The pause reason must be text of at most {} characters"),
    ("说明要是 {} 字以内的文字", "The note must be text of at most {} characters"),
    ("until 要是带时区、晚于现在的 ISO 时间", "until must be an ISO time with a time zone, later than now"),
    ("{} 要是 500 字以内的文字", "{} must be text of at most 500 characters"),
    ("定时任务「{}」没写 cwd，回答了没人接着做：只能 tell",
     "Scheduled task “{}” has no cwd, so no one would carry on after an answer: it can only tell"),
    ("不认识的输入：{*}", "Unknown input: {}"),
    ("日志已变化，请重读后再提交", "The log has changed. Read it again before submitting"),
    # The hub's HTTP API: kernel/http.ts
    ("要{*}自己的密钥", "Needs {}'s own key"),
    ("本人", "the owner", "要{*}自己的密钥"),
    ("接单程序", "the worker", "要{*}自己的密钥"),
    ("通道", "the channel", "要{*}自己的密钥"),
    ("来源", "the source", "要{*}自己的密钥"),
    ("要来源或接单程序的密钥", "Needs a source's or worker's key"),
    ("密钥已失效", "The key is no longer valid"),
    ("密钥名字不正确", "Invalid key name"),
    ("不是 JSON", "Not JSON"),
    ("要是一个 JSON 对象", "Must be a JSON object"),
    ("不认识的字段：{}", "Unknown fields: {}"),
    ("这个链接过期了。在装它的电脑上运行 agent-autoloop status，还没答的卡片都在那里，可以接着回答",
     "This link has expired. Run agent-autoloop status on the computer it's installed on: the unanswered cards are "
     "all there, and you can answer them"),
    ("这个来源不收 Webhook", "This source doesn't accept webhooks"),
    ("要有正确的 key 和 text，接单程序还要写 task，text 最多 20000 字；问你的写 task 和 ask",
     "Needs a valid key and text (a worker also gives task), with text of at most 20000 characters. "
     "To ask you, give task and ask"),
    ("这台接单程序没有这个定时任务", "This worker has no such scheduled task"),
    ("问你的只写 task 和 ask，ask 和回执里的一样：title、text、2 到 5 个 options",
     "To ask you, give only task and ask. ask is as in a receipt: title, text and 2 to 5 options"),
    ("claim 是这次领活的编号，最多 200 字", "claim is the ID of this claim, at most 200 characters"),
    ("写一句处理结果，最多 1000 字", "Write one sentence on the outcome, at most 1000 characters"),
    ("要说明是哪个版本", "Say which version"),
    ("名字不正确", "Invalid name"),
    ("since 要是带时区的 ISO 时间：补跑从这个时间起暂停时跳过的事件",
     "since must be an ISO time with a time zone: catching up takes the events skipped while paused from then on"),
    ("编号不正确", "Invalid ID"),
    ("日志序号不正确", "Invalid log position"),
    ("没有这条事件", "No such event"),
    ("缺规则名", "Missing rule name"),
    ("没有这个地址", "No such address"),
    ("请求最多 1024 KB", "Requests can be at most 1024 KB"),
    # Events and results handed to the hub: protocol/validate.ts, worker/contract.ts
    ("事件要是一个 JSON 对象", "An event must be a JSON object"),
    ("{} 要是文字", "{} must be text"),
    ("缺少 {}", "Missing {}"),
    ("{} 最多 {} 个字", "{} can be at most {} characters"),
    ("hops 要是非负整数", "hops must be a non-negative integer"),
    ("id 里有不完整的字符", "id has an incomplete character"),
    ("type 只能用小写字母、数字和 . _ -，以字母开头",
     "type can only use lowercase letters, digits and . _ -, starting with a letter"),
    ("subject 只能用字母、数字和 # . _ : / @ -", "subject can only use letters, digits and # . _ : / @ -"),
    ("link 要是网址，非 ASCII 的字要先编码", "link must be a URL, with non-ASCII characters encoded"),
    ("结果要是一个 JSON 对象", "A result must be a JSON object"),
    ("结果里有不认识的字段", "The result has unknown fields"),
    ("outcome 只能是 done、nothing、failed、cancelled", "outcome can only be done, nothing, failed or cancelled"),
    ("summary、error、session 最多 500 字", "summary, error and session can be at most 500 characters"),
    ("limitedUntil 只能跟 failed 一起交，要是带时区的 ISO 时间",
     "limitedUntil can only come with failed, as an ISO time with a time zone"),
    ("usage 要是对象，里面要是有限的非负数字", "usage must be an object of finite non-negative numbers"),
    ("ask 每一项要有 title、text 和 2 到 5 个 options，recommend 是其中一个的序号，最多 5 项",
     "Each ask item needs title, text and 2 to 5 options, with recommend as the index of one of them; "
     "at most 5 items"),
    ("notice 每一项要有 title 和 text，最多 10 项", "Each notice item needs title and text; at most 10 items"),
    ("resolve 每一项要有卡片编号和 1000 字以内的核实依据，最多 50 项",
     "Each resolve item needs a card ID and what was checked, in at most 1000 characters; at most 50 items"),
    ("later 每一项要有 key，以及带时区的 at 和 about，或者 cancel: true，最多 10 项",
     "Each later item needs key, and either at (with a time zone) and about, or cancel: true; at most 10 items"),
    ("events 最多 100 项", "events can have at most 100 items"),
    ("回执的代码块没有结尾：结尾的 ``` 要单独占一行",
     "The receipt's code block isn't closed: the closing ``` must be on a line of its own"),
    ("疑似回执的 JSON 代码块必须标记为 agent-autoloop",
     "A JSON code block that looks like a receipt must be marked agent-autoloop"),
    ("不是合法的 JSON：{*}", "Not valid JSON: {}"),
    ("回执要是一个 JSON 对象", "The receipt must be a JSON object"),
    ("回执里有不认识的字段 {}，只能是 {}", "The receipt has an unknown field {}; the only fields are {}"),
    ("没有这个协议类型：{*}", "No such protocol type: {}"),
    ("中台返回 {*}", "The hub returned {}"),
    # The rules check: protocol/rules.ts
    ("rules.json 有问题：\n{*}", "rules.json has problems:\n{}"),
    ("不是 JSON：{*}", "Not JSON: {}"),
    ("{}要是一个对象", "{} must be an object"),
    ("{}缺少 {}", "{} is missing {}"),
    ("{}的 {} {}", "{}: {} {}"),
    ("{}有不认识的字段 {}", "{} has an unknown field {}"),
    ("{}的 when ", "{}, when"),
    ("{}的 emits ", "{}, emits"),
    ("{}的定时永远不会到来：{*}", "{}: the schedule never comes: {}"),
    ("{}的 skill 和 prompt 至少写一个", "{}: give at least one of skill and prompt"),
    ("{}的 channels 不是已登记的通道：{*}", "{}: channels isn't a registered channel: {}"),
    ("rules.json 的 defaultChannels 不是已登记的通道：{*}", "rules.json: defaultChannels isn't a registered channel: {}"),
    ("规则名「{}」重复了", "The rule name “{}” is used twice"),
    ("规则「{}」", "Rule “{}”"),
    ("定时任务「{}」", "Scheduled task “{}”"),
    ("来源 {} ", "Source {}"),
    ("通道 {} ", "Channel {}"),
    ("来源 {} 是保留的，定时用规则的 cron", "Source {} is reserved: for schedules use a rule's cron"),
    ("来源的编号{}：{*}", "Source ID {}: {}"),
    ("通道的编号{}：{*}", "Channel ID {}: {}"),
    ("Agent 的编号{}：{*}", "Agent ID {}: {}"),
    ("组「{}」里的规则 parallel 要一致", "The rules in group “{}” must have the same parallel"),
    ("定时任务「{}」和别的规则或定时任务重名", "Scheduled task “{}” has the same name as another rule or scheduled task"),
    ("定时任务「{}」写了回答后照什么做，还要写 cwd：在哪接着做",
     "Scheduled task “{}” says what to do after an answer, so it also needs cwd: where to carry on"),
    ("定时任务「{}」写了 cwd，skill 和 prompt 至少写一个：回答后照什么做",
     "Scheduled task “{}” has cwd, so it needs at least one of skill and prompt: what to do after an answer"),
    ("不能为空", "can't be empty"),
    ("只能用小写字母、数字和 -", "can only use lowercase letters, digits and -"),
    (r"要是绝对目录（如 ~/code、/srv/app、C:\code 或 \\服务器\共享目录）",
     r"must be an absolute folder (such as ~/code, /srv/app, C:\code or \\server\share)"),
    ("要是一个对象", "must be an object"),
    ("要是一个列表", "must be a list"),
    ("要是文字的列表", "must be a list of text"),
    ("要是正整数", "must be a positive integer"),
    ("要是正整数（分钟）", "must be a positive integer (minutes)"),
    ("只能是 true 或 false", "can only be true or false"),
    ("要是 true 或 false", "must be true or false"),
    ("只能是 {}", "can only be {}"),
    ("要是通道编号的列表", "must be a list of channel IDs"),
    ("要是事件类型的列表", "must be a list of event types"),
    ("要是事件类型的列表，可以用 x.* 或 *", "must be a list of event types; x.* and * are allowed"),
    ("要是命令行的列表", "must be a list of command-line words"),
    ("要是一个程序的路径", "must be the path of a program"),
    ("要是字母或数字开头、不含空白的一个词，占位符只能用 {id}、{subject}",
     "must be one word with no spaces, starting with a letter or digit; the only placeholders are {{id}} and "
     "{{subject}}"),
    ("不是已登记的 Agent：{*}", "isn't a registered agent: {}"),
    ("不是已登记的 Agent", "isn't a registered agent"),
    ("不是已登记的来源：{*}", "isn't a registered source: {}"),
    ("不是已登记的来源", "isn't a registered source"),
    ("不是有效的 cron", "isn't a valid cron"),
    ("不是有效的时区", "isn't a valid time zone"),
    ("缺少规则", "No rules"),
    # Starting the hub, its files and settings: cli/main.ts, host/*
    ("规则没问题：{*}", "The rules are fine: {}"),
    ("读不到 {*}：{*}", "Can't read {}: {}"),
    ("找不到 {*}，被删掉或移走了？放回去就会接着用", "Can't find {}. Was it deleted or moved? Put it back to use it again"),
    ("没有权限读 {*}，改回能读的权限就会接着用", "No permission to read {}. Make it readable again to use it again"),
    ("{*} 坏了（应该是 43 个字符），中台不启动。从备份恢复这个文件；没有备份就删掉它，重启会生成新的，"
     "但已经发出的卡片链接和正在跑的轮次会失效。",
     "{} is damaged (it should be 43 characters), so the hub won't start. Restore the file from a backup. Without "
     "a backup, delete it and a new one is made on restart, but card links already sent and runs in progress stop "
     "working."),
    ("已经在跑了（进程 {}）", "Already running (process {})"),
    ("已经装过了：{*}", "Already installed: {}"),
    ("还没装好：先运行 agent-autoloop init", "Not set up yet: run agent-autoloop init first"),
    ("不认识的参数：{*}\n\n{*}", "Unknown arguments: {}\n\n{}"),
    ("--command 里有没配对的引号：{*}", "--command has an unmatched quote: {}"),
    ("找不到 {*}：先装好它，或者在 --command 里写它的完整路径。",
     "Can't find {}: install it first, or give its full path in --command."),
    ("这台电脑上没找到 Claude Code 或 Codex。先装好并登录，或者用 --command 指定别的命令行 Agent，"
     "比如 --command 'hermes chat -Q -q {prompt}'",
     "Neither Claude Code nor Codex was found on this computer. Install one and sign in, or name another "
     "command-line agent with --command, for example --command 'hermes chat -Q -q {{prompt}}'"),
    ("装好了。\n  Agent：{*}\n{*}  规则：{*}\n\n{*}", "Installed.\n  Agents: {}\n{}  Rules: {}\n\n{}"),
    ("  通道：桌面通知\n", "  Channels: desktop notifications\n"),
    ("先运行 {*} up 启动中台，再开一个终端运行 {*} try 跑一遍完整流程。",
     "Run {} up to start the hub, then run {} try in another terminal to go through the whole flow once."),
    ("运行 {*} try 跑一遍完整流程。", "Run {} try to go through the whole flow once."),
    ("系统服务起了，但中台 20 秒内没有应答。看看日志：{*}",
     "The system service started, but the hub didn't answer within 20 seconds. See the log: {}"),
    ("连不上中台 {*}：中台没在运行，或者刚启动还没好。在中台那台电脑上运行 agent-autoloop service install 启动它；"
     "刚装好、刚更新的等几秒再试。",
     "Can't reach the hub at {}: it isn't running, or has only just started. On the hub's computer, run "
     "agent-autoloop service install to start it; if it was just installed or updated, wait a few seconds and try "
     "again."),
    ("登录任务拉起的中台拿到了比你的桌面高的完整管理员权限，它派的每个 Agent 也会带着，所以没有装这个任务"
     "（Windows 自带的 Administrator 账号会这样）。{*}",
     "The hub that the login task started got full administrator rights, higher than your desktop's, and every "
     "agent it sends out would have them too, so the task wasn't installed (this happens with Windows' built-in "
     "Administrator account). {}"),
    ("Windows 不让这个账号建登录任务（拒绝访问）。{*}",
     "Windows won't let this account create the login task (access denied). {}"),
    ("可以改用「启动」文件夹：在 PowerShell 里运行下面这行，以后登录时由桌面以普通权限拉起中台，退出后照样自动重启，"
     "现在注销再登录一次就开始跑。这样起的中台不算系统服务：doctor 会说服务没在跑；重新运行安装器更新时加 --no-service，"
     "不然它又去建登录任务；更新之后注销再登录一次才用上新版。\n\n{*}",
     "You can use the Startup folder instead: run the line below in PowerShell. From then on the desktop starts "
     "the hub with normal rights when you sign in, and restarts it after it exits; sign out and back in once to "
     "start it now. A hub started this way isn't a system service: doctor will say the service isn't running, "
     "add --no-service when you run the installer again to update (otherwise it creates the login task again), "
     "and after an update sign out and back in once to use the new version.\n\n{}"),
    ("systemd unit 的值不能包含控制字符", "systemd unit values can't contain control characters"),
    ("这台电脑用的是系统级服务，运行 systemctl restart {} 才会用上新版。",
     "This computer uses a system-wide service: run systemctl restart {} to use the new version."),
    ("hub.listen 要写成 主机:端口（IPv6 用 [地址]:端口）：{*}", "hub.listen must be host:port ([address]:port for IPv6): {}"),
    ("hub.listen 的端口要在 1 到 65535 之间：{*}", "The hub.listen port must be between 1 and 65535: {}"),
    ("{*}。这个端口可能在 Windows 的系统保留范围里（Hyper-V、WSL 常占一段，重启后还会变），"
     "运行 netsh int ipv4 show excludedportrange protocol=tcp 查看；换一个范围外的端口：改 {*} 里的 url 和 hub.listen"
     "（hub.publicUrl 是本机地址时也改），再重启中台",
     "{}. This port may be in a range Windows reserves (Hyper-V and WSL often take one, and it changes after a "
     "restart); run netsh int ipv4 show excludedportrange protocol=tcp to see it. Pick a port outside the range: "
     "change url and hub.listen in {} (and hub.publicUrl too when it is a local address), then restart the hub"),
    ("{} 不是本机回环地址，中台会向这个地址所在的网络开放；前面要有 HTTPS 反向代理",
     "{} isn't a loopback address, so the hub would be open to that address's network; put an HTTPS reverse "
     "proxy in front of it"),
    ("不能直接运行 {*}：请在 command 写可执行文件，或用 node 运行脚本。",
     "Can't run {} directly: give an executable in command, or run the script with node."),
    ("插件名字不正确：{*}", "Invalid plugin name: {}"),
    ("没有 {} 的插件（plugins/{}/{}.ts）", "No plugin for {} (plugins/{}/{}.ts)"),
    ("验签没过", "Signature check failed"),
    ("中台出错了", "The hub ran into an error"),
    ("agent-autoloop {}（提交 {}）", "agent-autoloop {} (commit {})"),
    ("未发布", "unreleased"),
]

SLOT = re.compile(r"\{\*?\}")


class Template:
    def __init__(self, index, zh, en, inside):
        self.index, self.en = index, en
        self.literals = SLOT.split(zh)
        marks = SLOT.findall(zh)
        self.slots = [FREE if mark == "{*}" or (before.endswith("「") and after.startswith("」")) else VALUE
                      for mark, before, after in zip(marks, self.literals, self.literals[1:])]
        self.own = len(HAN.findall("".join(self.literals)))
        self.inside = inside
        # The engine drops a final 。 from a run's error, so a message may come without it.
        self.stop = zh.endswith("。") and len(self.literals[-1]) > 0

    def allowed(self, where):
        if where == ANY:
            return True
        if where == TOP:
            return self.own >= 2 and not self.inside
        return not self.inside or where in self.inside

    def ends(self, text):
        """Where the last literal can start, with and without the final 。."""
        last = self.literals[-1]
        found = [len(text) - len(last)] if text.endswith(last) else []
        if self.stop and text.endswith(last[:-1]):
            found.append(len(text) - len(last) + 1)
        return found

    def splits(self, text):
        """Every way the text fits this template, as the parts in its slots, shortest first."""
        first = self.literals[0]
        if not self.slots:
            if text == first or (self.stop and text == first[:-1]):
                yield []
            return
        if text.startswith(first):
            yield from self._from(text, len(first), 0, [end for end in self.ends(text) if end >= len(first)])

    def _from(self, text, start, slot, ends):
        if slot == len(self.slots) - 1:
            for end in ends:
                if end >= start and self._fits(slot, text[start:end]):
                    yield [text[start:end]]
            return
        literal, position = self.literals[slot + 1], start
        while (found := text.find(literal, position)) >= 0:
            value = text[start:found]
            if self._fits(slot, value):
                for rest in self._from(text, found + len(literal), slot + 1, ends):
                    yield [value, *rest]
            position = found + 1

    def _fits(self, slot, value):
        """A value is one line and not empty; free text can be anything."""
        return self.slots[slot] == FREE or (bool(value.strip()) and "\n" not in value)

    def fill(self, values):
        """The English, or None when a value part holds Chinese that is not an engine message."""
        parts = []
        for kind, value in zip(self.slots, values):
            english, known = render(value, self.index)
            if kind == VALUE:
                if not known:
                    return None
                english = english.replace("、", ", ").strip()
            parts.append(english)
        return self.en.format(*parts)


def _build():
    templates, by_text = [], {}
    for index, (zh, en, *inside) in enumerate(TABLE):
        if zh in by_text:
            raise ValueError(f"template listed twice: {zh!r}")
        by_text[zh] = index
        templates.append(Template(index, zh, en, inside))
    for template in templates:
        missing = [name for name in template.inside if name not in by_text]
        if missing:
            raise ValueError(f"unknown parent template {missing!r}")
        template.inside = {by_text[name] for name in template.inside}
    # The most specific first: the most Chinese of its own, then the longest.
    return sorted(templates, key=lambda t: (-t.own, -len("".join(t.literals))))


TEMPLATES = _build()


@lru_cache(maxsize=8192)
def render(text, where):
    """(English, whether every Chinese part was an engine message) for a text translated at `where`."""
    if not HAN.search(text):
        return text, True
    for template in TEMPLATES:
        if template.allowed(where):
            for values in template.splits(text):
                english = template.fill(values)
                if english is not None:
                    return english, True
    if "\n" in text:
        lines = [render(line, where) for line in text.split("\n")]
        return "\n".join(english for english, _ in lines), all(known for _, known in lines)
    return text, False


def translate(text, nested=False):
    """The English for an engine message, or the text unchanged when it is not one.

    `nested` allows the templates that only ever appear inside other messages; it is for checking the table."""
    if native_messages.get() or not isinstance(text, str) or not HAN.search(text):
        return text
    return render(text, ANY if nested else TOP)[0]


CRON = re.compile(r"(\S+) (\S+) \* \* \*")


def describe_schedule(every):
    """A schedule in English: the engine's own wording translated, and the intervals it leaves as cron in words."""
    if not isinstance(every, str):
        return every
    if HAN.search(every):
        return translate(every)
    match = CRON.fullmatch(every.strip())
    if not match:
        return every
    minute, hour = match.groups()
    chinese = native_messages.get()
    if minute == "*" and hour == "*":
        return "每分钟" if chinese else "Every minute"
    if minute.startswith("*/") and minute[2:].isdigit() and hour == "*":
        count = int(minute[2:])
        return f"每 {count} 分钟" if chinese else f"Every {count} minutes"
    if minute.isdigit() and hour == "*":
        if chinese:
            return "每小时" if int(minute) == 0 else f"每小时第 {int(minute)} 分钟"
        return "Every hour" if int(minute) == 0 else f"Every hour at :{int(minute):02d}"
    if minute.isdigit() and hour.startswith("*/") and hour[2:].isdigit():
        count = int(hour[2:])
        if chinese:
            return f"每 {count} 小时" + (f"的第 {int(minute)} 分钟" if int(minute) else "")
        words = f"Every {count} hours"
        return words if int(minute) == 0 else f"{words} at :{int(minute):02d}"
    return every


# Keys of the cards the engine writes itself. Agents' cards are thread:..., and sources and tasks elsewhere write
# source:..., elsewhere:... and elsewhere-ask:...: their words are theirs.
ENGINE_KEYS = ("hops:", "run:", "worker:", "limit:", "timer:", "rules:")


def is_engine_card(key, card):
    if not isinstance(key, str):
        return False
    if key.startswith(ENGINE_KEYS):
        return True
    # The one notice the engine adds to an agent's receipt, so it carries the agent's key.
    return (key.startswith("thread:") and card.get("kind") == "notice"
            and isinstance(card.get("title"), str) and UNREADABLE_RECEIPT.fullmatch(card["title"]) is not None)


def translate_card(card, key):
    """A copy of a card. When its key says the engine wrote it, its title, text and result are in English, and a title
    that was only a rule's name says what happened, in the request's language."""
    card = dict(card)
    if is_engine_card(key, card):
        title = card_title(key, card.get("title"), native_messages.get())
        for field in ("title", "text", "result"):
            if field in card:
                card[field] = translate(card[field])
        if title:
            card["title"] = title
    return card


def translate_run(run):
    run = dict(run)
    for field in ("summary", "error"):
        if field in run:
            run[field] = translate(run[field])
    return run


def translate_state(state, keys):
    """A copy of the hub's state view in English where the engine wrote it. `keys` maps card ids to their keys."""
    state = dict(state)
    if isinstance(state.get("runs"), list):
        state["runs"] = [translate_run(run) if isinstance(run, dict) else run for run in state["runs"]]
    for field in ("cards", "recentCards"):
        if isinstance(state.get(field), list):
            state[field] = [translate_card(card, keys.get(card.get("id"))) if isinstance(card, dict) else card
                            for card in state[field]]
    if isinstance(state.get("lines"), list):
        state["lines"] = [{**line, "every": describe_schedule(line["every"])}
                          if isinstance(line, dict) and "every" in line else line for line in state["lines"]]
    return state
