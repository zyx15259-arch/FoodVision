"""向后兼容的 SQLite 库存、收藏及偏好。"""
import sqlite3
import json
from pathlib import Path
from contextlib import contextmanager

DB_NAME = Path(__file__).resolve().parent / 'data' / 'food.db'
CATEGORIES = ['蔬菜','水果','肉类','蛋类','乳制品','豆制品','主食','其他']
UNITS = ['份','个','根','颗','盒','瓶','杯','袋','克','千克','毫升','升','片','块']
GROUPS = {
'蔬菜':'白菜 大白菜 西红柿 番茄 黄瓜 菠菜 西兰花 胡萝卜 生菜 青菜 芹菜 土豆 洋葱 蒜苔 大蒜 小葱 青椒 辣椒 韭菜 空心菜 西葫芦 豆角 冬瓜 南瓜 白萝卜 香菇 木耳 海带 紫菜 玉米',
'水果':'苹果 草莓 香蕉 橙子 梨 葡萄 西瓜 蓝莓 柠檬',
'肉类':'鸡胸肉 鸡肉 鸡翅 猪肉 五花肉 牛肉 羊肉 排骨 虾仁 香肠 鱼',
'蛋类':'鸡蛋 鸭蛋 鹌鹑蛋',
'乳制品':'牛奶 酸奶 原味酸奶 奶酪',
'豆制品':'豆腐 豆浆 豆干',
'主食':'面包 面条 大米 米饭 燕麦 燕麦脆'}
def guess_category(name):
    return next((c for c,s in GROUPS.items() if name in s.split()),'其他')

@contextmanager
def connect():
    import streamlit as st
    path = Path(st.session_state['_demo_dir'].name) / 'food.db'
    conn=sqlite3.connect(path, timeout=15)
    conn.row_factory=sqlite3.Row
    try:
        with conn: yield conn
    finally: conn.close()

def init_db():
    with connect() as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS foods (id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,quantity REAL NOT NULL,purchase_date TEXT,expiry_date TEXT)')
        cols={r['name'] for r in conn.execute('PRAGMA table_info(foods)')}
        if 'category' not in cols: conn.execute('ALTER TABLE foods ADD COLUMN category TEXT')
        if 'unit' not in cols: conn.execute('ALTER TABLE foods ADD COLUMN unit TEXT')
        for r in conn.execute("SELECT id,name FROM foods WHERE category IS NULL OR category=''").fetchall():
            conn.execute('UPDATE foods SET category=? WHERE id=?',(guess_category(r['name']),r['id']))
        conn.execute("UPDATE foods SET unit='份' WHERE unit IS NULL OR unit=''")
        conn.execute('CREATE TABLE IF NOT EXISTS favorites (recipe_id TEXT PRIMARY KEY, created_at TEXT DEFAULT CURRENT_TIMESTAMP)')
        conn.execute('CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL)')

def fields(name, qty, purchase, expiry, category=None, unit='份'):
    if not str(name).strip() or float(qty)<=0 or str(expiry)<str(purchase):
        raise ValueError('请检查名称、数量和日期。')
    return str(name).strip(),float(qty),str(purchase),str(expiry),category or guess_category(name),unit

def add_food(name, quantity, purchase_date, expiry_date, category=None, unit='份'):
    add_food_batch([(name,quantity,purchase_date,expiry_date,category,unit)])
def add_food_batch(records):
    with connect() as conn:
        conn.executemany('INSERT INTO foods(name,quantity,purchase_date,expiry_date,category,unit) VALUES(?,?,?,?,?,?)',[fields(*r) for r in records])
def get_items():
    with connect() as conn: return [dict(r) for r in conn.execute('SELECT * FROM foods ORDER BY id DESC')]
def get_foods():
    return [tuple(r[k] for k in ('id','name','quantity','purchase_date','expiry_date')) for r in get_items()]
def update_food(food_id,name,quantity,purchase_date,expiry_date,category=None,unit='份'):
    with connect() as conn:
        conn.execute('UPDATE foods SET name=?,quantity=?,purchase_date=?,expiry_date=?,category=?,unit=? WHERE id=?',(*fields(name,quantity,purchase_date,expiry_date,category,unit),food_id))
def delete_food(food_id):
    with connect() as conn: conn.execute('DELETE FROM foods WHERE id=?',(food_id,))
def favorite_ids():
    with connect() as conn: return [r['recipe_id'] for r in conn.execute('SELECT recipe_id FROM favorites ORDER BY created_at DESC')]
def toggle_favorite(recipe_id):
    with connect() as conn:
        if conn.execute('SELECT 1 FROM favorites WHERE recipe_id=?',(recipe_id,)).fetchone():
            conn.execute('DELETE FROM favorites WHERE recipe_id=?',(recipe_id,))
        else: conn.execute('INSERT INTO favorites(recipe_id) VALUES(?)',(recipe_id,))
def load_preferences():
    with connect() as conn:
        r=conn.execute("SELECT value FROM preferences WHERE key='recommendation'").fetchone()
        try: return json.loads(r['value']) if r else {}
        except ValueError: return {}
def save_preferences(p):
    with connect() as conn:
        conn.execute("INSERT OR REPLACE INTO preferences(key,value) VALUES('recommendation',?)",(json.dumps(p,ensure_ascii=False),))
