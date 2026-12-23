"""What an utterance means socially -- greeting, thanks, praise, teasing,
a request for help, finishing something, saying good night -- independent
of which command (if any) it also runs.

The intent registry answers "what should Nikki *do*" and only a handful of
its intents (PRAISE, GREETING_HELLO, BYE) touched the social side at all,
each in its own handler; "thanks", "you're amazing", "I finally finished
my essay" or "good night" reached no emotion whatsoever. commands.handle
runs every utterance through classify() before dispatch and hands the cue
to the emotion engine, so how she *feels* about what you said is decided
in one place, synchronously, before her reply is voiced.

Pure: regexes over the lowercased text, no state. A cue is an
emotion_rules event name (the user_* rows); None means the utterance has
no particular social weight. When several match, the earlier entry in
_CUES wins -- "thanks, good night" is good night; "thank you, I passed!"
is the accomplishment.
"""
from __future__ import annotations

import re

_GREETING_WORD = r"(hello|hi|hey|heya|hiya|howdy|yo|hey there|hi there|hello there)"
_ADDRESS = r"( (nikki|there|buddy|friend|you))*"
_SMALL_TALK = r"( how are you( doing| today)?| what'?s up| how'?s it going| how have you been)?"

_CUES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("user_said_goodnight", re.compile(
        r"\bhave a good ?night\b|(?<!\ba )\b(good ?night|nighty?[- ]night|night night|sweet dreams|"
        r"(going|off|heading|time) to (bed|sleep)|off to bed|bed ?time|"
        r"shubh ratri|sone ja rah[aei]|good night yaar)\b"
    )),
    ("user_said_goodbye", re.compile(
        r"^(ok(ay)? )?(bye|bye bye|goodbye|good bye|see (you|ya)( later| soon| tomorrow)?|"
        r"talk (to you )?(later|soon)|catch you later|later nikki|gotta go|got to go|"
        r"i'?m (leaving|heading out|off now)|chalt[aei] hoon|alvida|baad mein milte|bye yaar)\b"
    )),
    ("user_accomplished", re.compile(
        r"\b(i (finally |just )?(finished|completed|passed|aced|shipped|submitted|fixed it|did it|"
        r"got the job|got it working|got it to work)|i'?m (done|finished) with|"
        r"(we|i) did it|it (finally )?works|it'?s (finally )?working|"
        r"(?:^|kaam |sab |fix )ho gaya|ban gaya|crack kar liya)\b"
    )),
    ("user_friendly_bonding", re.compile(
        r"\b("
        r"are you (my|a) friend|are we friends|"
        r"you('?re| are) my (best )?friend|"
        r"thanks for being (my friend|here|there)|"
        r"glad you('?re| are) here|"
        r"do you care about me|do you care|"
        r"thank you for caring|thanks for listening|"
        r"always here for me|mer[aei] dost|tu best (hai|friend)"
        r")\b"
    )),
    ("user_thanked", re.compile(
        r"(?<!no )\b(thank you|thanks|thank u|thx|ty nikki|appreciate (it|you|that|the help)|"
        r"shukriya|dhanyavad|dhanyawad|bohot shukriya)\b"
    )),
    ("user_praised", re.compile(
        r"\b(good job|great job|nice job|well done|nice work|good work|great work|proud of you|"
        r"you rock|you('?re| are) a genius|love you|good girl|"
        r"you('?re| are) (so |really |the )?(amazing|awesome|great|best|smart|clever|cute|adorable|"
        r"wonderful|brilliant|sweet|funny|the best))\b"
    )),
    ("user_teased", re.compile(
        r"\b(you('?re| are) (so |really |such an? )?(dumb|stupid|silly|slow|useless|annoying|weird|lazy|"
        r"idiot|dork|nerd)|dummy|you suck|bad (bot|nikki|spider)|silly (bot|robot|spider)|loser)\b"
    )),
    ("user_greeted", re.compile(
        rf"(?:^({_GREETING_WORD}{_ADDRESS}{_SMALL_TALK}|"
        r"(?:namaste|namaskar|kaise ho|kaisi ho|kya haal(?: hai)?|sab badhiya)(?: nikki| yaar)?|"
        r"morning( nikki)?|what'?s up( nikki)?)$"
        r"|(?:^|\b(?:hey|hi|hello|yo)\s+(?:nikki\s+)?)good (?:morning|afternoon|evening)\b)"
    )),
    ("user_asked_help", re.compile(
        r"\b(help me|can you help|could you help|would you help|i need (your |some )?help|"
        r"need a hand|how do i|how can i|can you (show|explain|teach)|what should i|madad kar)\b"
    )),
    ("user_apologized", re.compile(
        r"\b(sorry|my bad|i apologize|i am sorry|i'm sorry|pardon me|excuse me|forgive me|maaf kar(?:o|na)?)\b"
    )),
    ("user_expressed_tired", re.compile(
        r"\b("
        r"i'?m (so |really )?(tired|exhausted|sleepy|drained|beat|pooped)|"
        r"had a long day|need to rest|need some sleep|"
        r"hardly slept|sleep deprived|barely slept|"
        r"can'?t keep my eyes open|eyes (are )?(burning|heavy)|"
        r"thak gay[aei]|bohot thak|bahut thak|neend aa rahi|thakan"
        r")\b"
    )),
    ("user_expressed_stressed", re.compile(
        r"\b(i'?m (so |really )?(stressed|overwhelmed|anxious)|too much work|so much work|stressed out|"
        r"brain (is )?fried|burnt out|burnout|head hurts|headache|so much pressure|"
        r"tension(?: ho rahi| hai)?|pareshan|sar dard|bahut kaam|bohot kaam)\b"
    )),
    ("user_expressed_sad", re.compile(
        r"\b(i'?m (so |really )?(sad|down|unhappy|depressed|lonely)|feeling (sad|down|blue|low|lonely)|"
        r"not feeling great|heartbroken|feel (so )?alone|nobody to talk to|rough day|having a bad day|rough week|"
        r"mood off|udaas|dukhi|bura lag raha|bohot akela|bahut akela|mann nahi)\b"
    )),
    ("user_expressed_happy", re.compile(
        r"\b(i'?m (so |really )?(happy|excited|glad|thrilled|pumped)|feeling (great|wonderful|fantastic|amazing)|"
        r"(?:ekdum )?mast|badhiya(?: lag raha)?|bohot khush|bahut khush|maza aa gaya)\b"
    )),
    ("user_expressed_bored", re.compile(
        r"\b(i'?m (so |really )?bored|boredom|nothing to do|so boring|entertain me|"
        r"bore ho rah[aei]|kuch karne ko nahi)\b"
    )),
    ("user_asked_chat", re.compile(
        r"\b(can we talk|let'?s talk|talk to me|let'?s chat|want to chat|tell me something|tell me a story|"
        r"baat kar(?:te|o|ni)|kuch sunao)\b"
    )),
    ("user_curious_about_nikki", re.compile(
        r"\b("
        r"who are you|what can you do|"
        r"what'?s your story|tell me about yourself|"
        r"how are you feeling|what do you think"
        r")\b"
    )),
    ("user_affectionate", re.compile(
        r"\b(you'?re (so |really )?(cute|sweet|pretty|lovely)|i like you|love you nikki|best friend)\b"
    )),
    ("user_expressed_frustrated", re.compile(
        r"\b(i'?m (so |really )?(frustrated|annoyed|irritated|mad)|this is frustrating|it'?s not working|ugh+|"
        r"dimag kharab|pak gay[aei]|kyu nahi chal raha)\b"
    )),
)

_PUNCTUATION = re.compile(r"[^\w\s']")
_CONTRACTIONS = (
    (re.compile(r"\bi am\b"), "i'm"),
    (re.compile(r"\byou are\b"), "you're"),
    (re.compile(r"\bit is\b"), "it's"),
    (re.compile(r"\blet us\b"), "let's"),
    (re.compile(r"\bthat is\b"), "that's"),
)


def normalize(text: str) -> str:
    clean = " ".join(_PUNCTUATION.sub(" ", text.lower()).split())
    for pattern, contracted in _CONTRACTIONS:
        clean = pattern.sub(contracted, clean)
    return clean


def classify(text: str | None) -> str | None:
    """The social cue in `text` (an emotion_rules user_* event), or None."""
    if not text:
        return None
    clean = normalize(text)
    for cue, pattern in _CUES:
        if pattern.search(clean):
            return cue
    return None
