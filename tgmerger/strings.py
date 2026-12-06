"""All user-facing text, in English (en) and Burmese (my).

To add a language, copy the "en" block, translate every value and keep the
{placeholders} unchanged. tests/test_strings.py checks that keys and
placeholders match.
"""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "help": (
            "🎬 Forward the video parts to me in order, then send /merge. "
            "I'll send back one full video.\n\n"
            "/merge – merge the waiting videos\n"
            "/list – what's waiting\n"
            "/cancel – clear the list or stop a merge\n"
            "/status – your merge status\n"
            "/myid – your Telegram ID"
        ),
        "not_allowed": "⛔ You can't use this bot yet. Send this ID to the bot's admin: {user_id}",
        "duplicate": "🔁 This video is already in your list.",
        "parts_limit": "⚠️ Up to {max} parts per merge. Send /merge, or /cancel to start over.",
        "need_two": "Forward at least 2 videos to merge.",
        "received": ("📥 {n} parts received · {size} · {duration}\n"
                     "Forward more parts, or press Merge (or send /merge) when all are in."),
        "btn_merge": "🔀 Merge now",
        "already_merging": "⏳ Your merge is still in progress. Please wait, or send /cancel.",
        "queue_full": "🚦 The bot is busy right now. Please try again later.",
        "too_big": "⚠️ These parts add up to {size}. One merge can be at most {max}.",
        "queued": "⏳ Queued · {n} parts · {size} · position {position}",
        "order_prompt": "⚠️ The parts aren't in the same order as in the channel. How should I merge them?",
        "btn_as_sent": "Merge as sent",
        "btn_sort": "Sort by channel order",
        "btn_cancel": "❌ Cancel",
        "btn_retry": "🔁 Retry",
        "btn_discard": "🗑 Discard",
        "downloading": "⬇️ Downloading {i}/{n} ({done} / {total})",
        "merging": "🔧 Merging… ({reencode} parts need converting)",
        "uploading": "⬆️ Uploading {percent}%",
        "done_caption": "{title}\n✅ Full version · {n} parts · {duration}",
        "failed": "❌ Merge failed: {reason}",
        "err_disk": "not enough disk space (need {need}, free {free})",
        "cancelled": "🛑 Cancelled.",
        "cleared": "🧹 Cleared {n} videos.",
        "nothing_waiting": "No videos waiting.",
        "list": "📋 {n} videos waiting · {size} · {duration}",
        "status_none": "No merge in progress.",
        "status": "Status: {state} · position: {position}",
        "myid": "Your Telegram ID: {user_id}",
        "restarted": "🔄 The bot restarted. Your merge will start again.",
        "offline_warn": (
            "⚠️ The bot was offline from {since} to {until}. "
            "Check /list and re-forward any part without a 👍."
        ),
        "allowed": "✅ {user_id} can now use the bot.",
        "denied": "🚫 {user_id} can no longer use the bot.",
        "users": "Allowed users: {ids}",
    },
    "my": {
        "help": (
            "🎬 ဗီဒီယိုအပိုင်းတွေကို အစဉ်လိုက် forward လုပ်ပြီး /merge ပို့ပါ။ "
            "အပိုင်းအားလုံးကို ဗီဒီယိုတစ်ခုတည်းအဖြစ် ပြန်ပို့ပေးပါမယ်။\n\n"
            "/merge – စောင့်နေတဲ့ ဗီဒီယိုတွေကို ပေါင်းမယ်\n"
            "/list – စောင့်နေတဲ့ ဗီဒီယိုများ\n"
            "/cancel – စာရင်းဖျက်မယ် (သို့) ပေါင်းနေတာကို ရပ်မယ်\n"
            "/status – ပေါင်းနေတဲ့ အခြေအနေ\n"
            "/myid – သင့် Telegram ID"
        ),
        "not_allowed": "⛔ ဒီ bot ကို သုံးခွင့်မရှိသေးပါ။ ဒီ ID ကို bot admin ဆီ ပို့ပေးပါ: {user_id}",
        "duplicate": "🔁 ဒီဗီဒီယိုက စာရင်းထဲမှာ ရှိပြီးသားပါ။",
        "parts_limit": "⚠️ တစ်ကြိမ်ကို အပိုင်း {max} ခုအထိသာ ရပါတယ်။ /merge ပို့ပါ (သို့) /cancel နဲ့ ပြန်စပါ။",
        "need_two": "ပေါင်းဖို့ ဗီဒီယို အနည်းဆုံး ၂ ခု forward လုပ်ပေးပါ။",
        "received": ("📥 အပိုင်း {n} ခု ရောက်ပြီ · {size} · {duration}\n"
                     "ကျန်တဲ့အပိုင်းတွေ ဆက် forward လုပ်ပါ။ အားလုံးရောက်ရင် Merge ကိုနှိပ်ပါ (သို့) /merge ပို့ပါ။"),
        "btn_merge": "🔀 ပေါင်းမယ်",
        "already_merging": "⏳ သင့်ဗီဒီယိုကို ပေါင်းနေဆဲပါ။ ပြီးတဲ့အထိ စောင့်ပေးပါ (သို့) /cancel ပို့ပါ။",
        "queue_full": "🚦 Bot အလုပ်များနေပါတယ်။ ခဏနေမှ ပြန်ကြိုးစားပေးပါ။",
        "too_big": "⚠️ အပိုင်းတွေ စုစုပေါင်း {size} ရှိပါတယ်။ တစ်ကြိမ်ကို {max} အထိသာ ပေါင်းနိုင်ပါတယ်။",
        "queued": "⏳ တန်းစီထားပါပြီ · {n} ပိုင်း · {size} · အမှတ်စဉ် {position}",
        "order_prompt": "⚠️ အပိုင်းတွေရဲ့ အစဉ်က channel ထဲက အစဉ်နဲ့ မတူပါဘူး။ ဘယ်လို ပေါင်းမလဲ?",
        "btn_as_sent": "ပို့တဲ့အတိုင်း ပေါင်းမယ်",
        "btn_sort": "Channel အစဉ်အတိုင်း စီမယ်",
        "btn_cancel": "❌ မလုပ်တော့ဘူး",
        "btn_retry": "🔁 ထပ်ကြိုးစားမယ်",
        "btn_discard": "🗑 ဖျက်မယ်",
        "downloading": "⬇️ ဒေါင်းလုဒ်ဆွဲနေပါတယ် {i}/{n} ({done} / {total})",
        "merging": "🔧 ပေါင်းနေပါတယ်… (format ပြောင်းရမယ့် အပိုင်း {reencode} ခု)",
        "uploading": "⬆️ တင်နေပါတယ် {percent}%",
        "done_caption": "{title}\n✅ အပြည့်အစုံ · {n} ပိုင်း · {duration}",
        "failed": "❌ ပေါင်းလို့ မရပါ: {reason}",
        "err_disk": "disk နေရာ မလောက်ပါ (လိုအပ်: {need}၊ ကျန်: {free})",
        "cancelled": "🛑 ရပ်လိုက်ပါပြီ။",
        "cleared": "🧹 ဗီဒီယို {n} ခုကို ဖယ်ရှားလိုက်ပါပြီ။",
        "nothing_waiting": "စောင့်နေတဲ့ ဗီဒီယို မရှိပါ။",
        "list": "📋 ဗီဒီယို {n} ခု စောင့်နေပါတယ် · {size} · {duration}",
        "status_none": "ပေါင်းနေတဲ့ အလုပ် မရှိပါ။",
        "status": "အခြေအနေ: {state} · အမှတ်စဉ်: {position}",
        "myid": "သင့် Telegram ID: {user_id}",
        "restarted": "🔄 Bot ပြန်စတင်ခဲ့ပါတယ်။ သင့်ဗီဒီယိုကို ထပ်ပေါင်းပေးပါမယ်။",
        "offline_warn": (
            "⚠️ Bot က {since} ကနေ {until} အထိ offline ဖြစ်နေခဲ့ပါတယ်။ "
            "/list ကို စစ်ပြီး 👍 မရတဲ့ အပိုင်းတွေကို ပြန် forward လုပ်ပေးပါ။"
        ),
        "allowed": "✅ {user_id} ကို ခွင့်ပြုလိုက်ပါပြီ။",
        "denied": "🚫 {user_id} ကို ခွင့်ပြုချက် ပြန်ရုပ်လိုက်ပါပြီ။",
        "users": "ခွင့်ပြုထားသူများ: {ids}",
    },
}


def t(lang: str, key: str, **kw: object) -> str:
    """Return the text for key in lang (falling back to English), formatted with kw."""
    table = STRINGS.get(lang, STRINGS["en"])
    template = table.get(key, STRINGS["en"][key])
    return template.format(**kw)
