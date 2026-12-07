-- Rule-owned species defaults; safe to repeat after births and restarts.
ALTER TABLE animals ADD COLUMN IF NOT EXISTS nocturnal BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE animals ADD COLUMN IF NOT EXISTS signature_action TEXT;
WITH mapping(species, label, nocturnal, signature_action) AS (VALUES
    ('peacock', '孔雀', false, 'peacock_0'),
    ('parrot', '鹦鹉', false, 'parrot_0'),
    ('hummingbird', '蜂鸟', false, 'hummingbird_0'),
    ('chameleon', '变色龙', false, 'chameleon_0'),
    ('hippo', '河马', false, 'hippo_0'),
    ('penguin', '企鹅', false, 'penguin_0'),
    ('kangaroo', '袋鼠', false, 'kangaroo_0'),
    ('turtle', '乌龟', false, 'turtle_0'),
    ('owl', '猫头鹰', true, 'owl_0'),
    ('raccoon', '浣熊', true, 'raccoon_0'),
    ('flamingo', '火烈鸟', false, 'flamingo_0'),
    ('koala', '考拉', false, 'koala_0'),
    ('lion', '狮子', false, 'lion_0'),
    ('butterfly', '蝴蝶', false, 'butterfly_0'),
    ('tree_frog', '树蛙', false, 'tree_frog_0'),
    ('elephant', '大象', false, 'elephant_0'),
    ('giraffe', '长颈鹿', false, 'giraffe_0'),
    ('zebra', '斑马', false, 'zebra_0'),
    ('cat', '猫', false, 'cat_0'),
    ('rabbit', '兔子', false, 'rabbit_0'),
    ('red_panda', '小熊猫', false, 'red_panda_0'),
    ('deer', '鹿', false, 'deer_0'),
    ('panda', '熊猫', false, 'panda_0'),
    ('bamboo_rat', '竹鼠', false, 'bamboo_rat_0'),
    ('polar_bear', '北极熊', false, 'polar_bear_0'),
    ('arctic_fox', '北极狐', false, 'arctic_fox_0'),
    ('monkey', '猴子', false, 'monkey_0'),
    ('snake', '蛇', false, 'snake_0'),
    ('bird', '鸟', false, 'bird_0'),
    ('duck', '鸭子', false, 'duck_0'),
    ('frog', '青蛙', false, 'frog_0'),
    ('fox', '狐狸', true, 'fox_0'),
    ('hedgehog', '刺猬', true, 'hedgehog_0'),
    ('crocodile', '鳄鱼', false, 'crocodile_0'),
    ('reindeer', '驯鹿', false, 'reindeer_0'),
    ('snowleopard', '雪豹', false, 'snowleopard_0'),
    ('rhino', '犀牛', false, 'rhino_0'),
    ('golden_monkey', '金丝猴', false, 'golden_monkey_0'),
    ('binturong', '熊狸', true, 'binturong_0'),
    ('bamboo_partridge', '竹鸡', false, 'bamboo_partridge_0'),
    ('bat', '蝙蝠', true, 'bat_0')
), matched AS (
    SELECT a.id, COALESCE(by_label.nocturnal, by_key.nocturnal, false) AS nocturnal,
           COALESCE(by_label.signature_action, by_key.signature_action) AS signature_action
    FROM animals a
    LEFT JOIN mapping by_label ON by_label.label = a.species_label
    LEFT JOIN mapping by_key ON by_key.species = a.species
)
UPDATE animals a SET nocturnal=m.nocturnal, signature_action=m.signature_action
FROM matched m WHERE a.id=m.id
AND (a.nocturnal IS DISTINCT FROM m.nocturnal OR a.signature_action IS DISTINCT FROM m.signature_action);
