"""What a spoken phrase means. Nothing here listens or moves anything.

Only whole phrases of the own list are commands. The word "stop" counts anywhere.
"""
import json
import re

from .safety import Refused

LANGUAGES = ("en", "ru")
STOP = {"en": "stop", "ru": "стоп"}
MOVES = ("rest", "pose", "movement", "model")          # these wait for a "yes" in the window
OTHERS = ("record", "finish", "keep", "again")
NAMED = {"pose": "poses", "movement": "movements"}     # these need the id of a pose or a movement
LONGEST, MOST = 60, 40                                 # letters of a phrase, commands in the list
COMMANDS = [
    {"id": "rest", "action": "rest", "what": None, "en": "go to rest", "ru": "иди в покой"},
    {"id": "model", "action": "model", "what": None, "en": "start the model", "ru": "запусти модель"},
    {"id": "record", "action": "record", "what": None, "en": "start recording", "ru": "начни запись"},
    {"id": "finish", "action": "finish", "what": None, "en": "finish recording", "ru": "закончи запись"},
    {"id": "keep", "action": "keep", "what": None, "en": "save recording", "ru": "сохрани запись"},
    {"id": "again", "action": "again", "what": None, "en": "record again", "ru": "перепиши запись"},
]

# Ordinary words that are no commands. Without them every sound is pressed into the list: other speech in Russian then "says" stop several times a minute.
ORDINARY = {
    "en": """the a an and or but of to in on at for from with by as is are was were be been it this that these those i you he she we they me him her us them my your his our their
        not no yes do did does have has had will would can could should may there here what which who when where why how all some any one two three four five ten hundred first more most
        very just also then now so if about up down out over after before time year day people man thing way work word water hand house place part said say says see think know get got make
        made go goes going come came take look good new big small other than into only its start still most must best last lost cost post past east west first test store story history""",
    "ru": """и в во не на я ты он она оно мы вы они что это этот эта эти тот та те как а но да нет же бы по к ко из изо у за от о об для до при про без под над через между после перед
        так вот уже или если когда где куда откуда почему потому чтобы тоже также ещё очень только можно нужно надо быть был была было были есть будет сейчас теперь потом тогда здесь там сюда
        туда все всё весь вся сам себя меня тебя его её их нас вас мне тебе ему ей им нам вам мой твой свой наш ваш который которая которые какой такой другой один одна два три четыре пять
        десять двести тысяча тысяч первый год года лет день время раз дело человек люди жизнь рука дом город страна мир место часть работа слово вода стоит столько просто часто сказал говорит
        говорю думаю знаю хочу может могу делать сделал идёт иду давай ладно хорошо плохо большой новый много мало больше меньше более самый начать конец того этого никто ничего
        восток доступ доступный доступно выступает выступать поступление поступать стоимость столица сторона стороны столкновение общество система станция история остров пусть пустой постоянно
        поставить оставить представить доставка область возможность скорость новости крупный автобус турист известный количество качество достоинство путешествие"""}


def words(text):
    """Small letters, no signs, "ё" and "е" are the same."""
    return re.sub(r"[\W\d_]+", " ", text.lower().replace("ё", "е")).split()


def _apart(a, b):
    """How many letters must be changed to make one word from the other."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(new[-1] + 1, row[j] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]


def grammar(phrases, language, known=lambda word: True):
    """What the recognizer may hear. Words like "stop" are left out of the ordinary ones, otherwise they would be heard instead of it."""
    own = {word for phrase in phrases for word in phrase.split()}
    ordinary = [word for word in dict.fromkeys(ORDINARY[language].split()) if word not in own and _apart(word, STOP[language]) > 2 and known(word)]
    return json.dumps([STOP[language], *phrases, *ordinary, "[unk]"], ensure_ascii=False)


def meaning(text, commands, language):
    """Id of the command, or None."""
    said = words(text)
    if STOP[language] in said:
        return "stop"
    return next((one["id"] for one in commands if said and words(one[language]) == said), None)


def clean(commands, things):
    """The list as it is saved. things: shelves of the library, a command for something that is gone is refused."""
    if not isinstance(commands, list) or len(commands) > MOST:
        raise ValueError("commands")
    found = []
    for number, one in enumerate(commands, 1):
        action, what = one["action"], one.get("what")
        if action in NAMED:
            if what not in things[NAMED[action]]:
                raise ValueError(what)
        elif action in MOVES or action in OTHERS:
            what = None
        else:
            raise ValueError(action)
        made = {"id": f"{action}-{what}" if what else action, "action": action, "what": what}
        for language in LANGUAGES:
            phrase = " ".join(re.sub(r"[^\w\s'-]|\d|_", " ", str(one[language]).lower()).split())[:LONGEST].strip()
            if not phrase:
                raise Refused("phrase_empty")
            if len(phrase.split()) < 2:
                raise Refused("phrase_short", text=phrase)
            if STOP[language] in words(phrase):
                raise Refused("phrase_stop", text=phrase)
            if any(words(phrase) == words(other[language]) for other in found):
                raise Refused("phrase_twice", text=phrase)
            made[language] = phrase
        if any(other["id"] == made["id"] for other in found):
            raise Refused("command_twice", text=made["en"])
        found.append(made)
    return found
