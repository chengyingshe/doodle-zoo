"""Rule-owned species identity and context-tagged signature pools."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Signature:
    id: str
    label: str
    context: str
    animation: str

# Each row is key, Chinese label, then three label/context/animation triples.
_ROWS = '''
peacock|孔雀|开屏啦/any/sparkle|抖尾羽/sunny/sway|对着好友炫耀/friend/spin
parrot|鹦鹉|学舌中/any/note|歪头打量你/fed/sway|扑腾翅膀/sunny/hop
hummingbird|蜂鸟|悬停采蜜/sunny/sparkle|快速振翅/any/none|追花瓣/friend/hop
chameleon|变色龙|慢慢变色/any/none|吐舌头/fed/none|转眼睛/any/sway
hippo|河马|打哈欠/any/none|喷水花/water/splash|泡澡冒泡/water/sparkle
penguin|企鹅|滑行中/any/hop|拍肚皮/fed/stretch|排队散步/friend/sway
kangaroo|袋鼠|蹦蹦跳跳/any/hop|育儿袋探头/any/sway|跳高高/sunny/hop
turtle|乌龟|伸长脖子/any/stretch|晒壳/sunny/none|慢慢爬行/any/none
owl|猫头鹰|咕咕——/night/note|转头看你/any/sway|展翅/night/stretch
raccoon|浣熊|洗食物/water/splash|翻口袋/any/sway|抱果子啃/fed/none
flamingo|火烈鸟|单腿站着休息/any/none|梳理粉羽毛/sunny/sway|展翅/friend/stretch
koala|考拉|抱着树打盹/any/zzz|啃叶子/fed/none|慢动作伸懒腰/sunny/stretch
lion|狮子|威风凛凛/any/none|低吼/night/none|甩鬃毛/sunny/sway
butterfly|蝴蝶|翩翩起舞/sunny/sparkle|停在花上/any/none|绕朋友飞/friend/spin
tree_frog|树蛙|呱呱叫/rain/note|鼓腮帮/any/stretch|跳荷叶/water/hop
elephant|大象|扇耳朵/any/sway|卷鼻子/fed/stretch|鼻子喷水/water/splash
giraffe|长颈鹿|弯脖子吃叶子/any/stretch|蹭蹭朋友/friend/heart|踮脚望远/sunny/stretch
zebra|斑马|小跑/any/hop|甩尾巴/sunny/sway|并肩踏步/friend/hop
cat|猫|舔爪子/any/none|翻肚皮/sunny/stretch|蹭蹭好友/friend/heart
rabbit|兔子|抖耳朵/any/sway|开心蹦跳/fed/hop|闻闻伙伴/friend/heart
red_panda|小熊猫|爬树/any/hop|晃尾巴/any/sway|抱果子/fed/none
deer|鹿|跳跃/any/hop|竖耳倾听/any/sway|轻蹭朋友/friend/heart
panda|熊猫|滚来滚去/any/spin|抱竹子/fed/none|伸个懒腰/sunny/stretch
bamboo_rat|竹鼠|挖竹笋/any/hop|鼓起腮帮/fed/stretch|探头探脑/any/sway
polar_bear|北极熊|抖抖毛/any/sway|拍水花/water/splash|躺着伸展/any/stretch
arctic_fox|北极狐|扑雪堆/any/hop|蓬松尾巴/any/sway|挨着朋友/friend/heart
monkey|猴子|荡秋千/any/sway|翻跟头/sunny/spin|分享果子/friend/heart
snake|蛇|盘起来休息/any/none|伸展身体/sunny/stretch|吐信子/any/sway
bird|鸟|唱歌/any/note|梳理羽毛/sunny/sway|扑水洗澡/water/splash
duck|鸭子|梳理羽毛/any/sway|扑腾水花/water/splash|嘎嘎打招呼/friend/note
frog|青蛙|呱呱叫/rain/note|鼓起腮帮/any/stretch|跳进水里/water/hop
fox|狐狸|摇尾巴/any/sway|竖耳听风/night/none|绕着朋友转/friend/spin
hedgehog|刺猬|缩成一团/any/none|嗅嗅果子/fed/sway|小步夜游/night/hop
crocodile|鳄鱼|晒太阳张嘴/sunny/stretch|尾巴拍水/water/splash|慢慢眨眼/any/none
reindeer|驯鹿|甩甩头/any/sway|轻踏蹄子/any/hop|与好友碰角/friend/heart
snowleopard|雪豹|伸懒腰/any/stretch|甩长尾巴/any/sway|轻轻扑跳/sunny/hop
rhino|犀牛|泥里打滚/any/spin|甩耳朵/any/sway|踩水坑/water/splash
golden_monkey|金丝猴|梳理金毛/any/sway|树枝间跳跃/sunny/hop|分享果实/friend/heart
binturong|熊狸|尾巴卷树枝/any/stretch|夜里嗅果香/night/sway|抱着果子/fed/none
bamboo_partridge|竹鸡|竹间踱步/any/hop|抖抖羽毛/sunny/sway|呼唤同伴/friend/note
bat|蝙蝠|倒挂休息/any/zzz|展开翅膀/night/stretch|轻声回应/friend/note
'''
SPECIES_LABELS = {}
SIGNATURE_POOLS = {}
for _row in _ROWS.strip().splitlines():
    _key, _label, *_actions = _row.split('|')
    SPECIES_LABELS[_label] = _key
    SIGNATURE_POOLS[_key] = tuple(Signature(f'{_key}_{i}', *a.split('/')) for i, a in enumerate(_actions))
NOCTURNAL_SPECIES = frozenset({'owl', 'raccoon', 'bat', 'hedgehog', 'fox', 'binturong'})


def species_key(animal: dict) -> str:
    # Label wins for custom species and explicit sub-species (tree frog, golden monkey).
    label = animal.get('species_label') or animal.get('speciesLabel')
    return SPECIES_LABELS.get(label, animal.get('species', 'custom'))


def behavior_fields(animal: dict) -> tuple[bool, str | None]:
    key = species_key(animal)
    pool = SIGNATURE_POOLS.get(key, ())
    return key in NOCTURNAL_SPECIES, pool[0].id if pool else None


def eligible_actions(animal: dict, contexts: set[str], counts: dict) -> list[Signature]:
    return [a for a in SIGNATURE_POOLS.get(species_key(animal), ())
            if a.context in contexts | {'any'} and counts.get(a.id, 0) < 2]
