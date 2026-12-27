"""本地菜谱图片解析：按菜谱 ID/名称查找，缺图时仅展示明确标记的食材示意。"""
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / 'assets'
EXTS = ('.webp', '.jpg', '.jpeg', '.png')
THUMBS = {
    '西红柿':'tomato.webp', '番茄':'tomato.webp',
    '西兰花':'broccoli.webp', '草莓':'strawberry.webp',
    '鸡胸肉':'chicken.webp', '鸡肉':'chicken.webp',
    '牛奶':'milk.webp', '酸奶':'yogurt.webp',
}

def resolve_recipe_image(recipe, assets_dir=ASSETS):
    """只使用手工确认的 ID/菜名图片或菜谱自身配置；自动下载图片需人工确认。"""
    assets_dir = Path(assets_dir)
    for folder in (assets_dir/'recipes', assets_dir):
        for stem in (str(recipe['id']), str(recipe['name'])):
            for ext in EXTS:
                path = folder/(stem+ext)
                if path.is_file() and not path.with_suffix('.json').exists():
                    return path, '菜谱参考图'
    if recipe.get('image'):
        path = assets_dir/recipe['image']
        if path.is_file() and not path.with_suffix('.json').exists():
            return path, '菜谱参考图'
    return None, '暂无菜品图片'

def recipe_cover(recipe, assets_dir=ASSETS):
    """返回封面和类型（便于单元测试）。"""
    return resolve_recipe_image(recipe, assets_dir)
