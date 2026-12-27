"""使用库存和用户约束的可解释菜谱规划器（本地规则排序）。"""
from datetime import date
from pathlib import Path
import json

recipes=json.loads((Path(__file__).parent/'recipes.json').read_text(encoding='utf-8'))
BY_ID={r['id']: r for r in recipes}
DEFAULT={'category':'全部','minutes':0,'taste':'不限','min_score':0,'max_missing':99,'prioritize':True,'target_foods':[]}
NEAR_DAYS=4
def normalize_food(name):
    name=str(name).strip()
    return {'番茄':'西红柿','大白菜':'白菜','原味酸奶':'酸奶','西红柿（番茄）':'西红柿'}.get(name,name)
def days_left(item,today=None):
    try: return (date.fromisoformat(str(item['expiry_date'])[:10])-(today or date.today())).days
    except (ValueError,TypeError,KeyError): return None
def stock_index(items,today=None):
    result={}
    for i in items:
        d=days_left(i,today)
        if d is None or d<0 or float(i['quantity'])<=0: continue
        name=normalize_food(i['name'])
        result[name]=min(d,result.get(name,d))
    return result
def rank_recipes(items,params=None,today=None,include_unmatched=False):
    p={**DEFAULT,**(params or {})}
    stock=stock_index(items,today)
    results=[]
    for recipe in recipes:
        options=recipe.get('fruit_options')
        if options:
            names=list(dict.fromkeys(normalize_food(n) for n in options))
            have=[n for n in names if n in stock]
            need=max(0,int(recipe.get('fruit_min_types',2))-len(have))
            missing=[f'还需{need}种水果（可任选）'] if need else []
        else:
            names=list(dict.fromkeys(normalize_food(i['name']) for i in recipe['ingredients']))
            have=[n for n in names if n in stock]
            missing=[n for n in names if n not in stock]
        urgent=sorted([n for n in have if stock[n]<=p.get('reminder_days',NEAR_DAYS)],key=stock.get)
        score=min(len(have)/max(1,int(recipe.get('fruit_min_types',2))),1.0) if options else len(have)/len(names)
        if not have and not include_unmatched: continue
        if p['category']!='全部' and p['category']!=recipe['category']: continue
        if p['minutes'] and recipe['minutes']>p['minutes']: continue
        if p['taste']!='不限' and recipe['taste']!=p['taste']: continue
        if score*100+1e-8<p['min_score'] or len(missing)>p['max_missing']: continue
        if p['target_foods'] and not set(have).intersection(p['target_foods']): continue
        reason=(f'已有 {len(have)} 种可选水果，建议至少 {recipe.get("fruit_min_types",2)} 种，可自由搭配' if options else f'已有 {len(have)}/{len(names)} 种主料')
        if urgent and p["prioritize"]: reason+= '；优先使用'+ '、'.join(f'{n}（剩{stock[n]}天）' for n in urgent)
        if missing: reason+= ('；'+missing[0] if options else f'；还缺 {len(missing)} 种')
        visible_recipe = {**recipe, 'ingredients': [{'name':n,'amount':'适量'} for n in have] + [{'name':n,'amount':'任选'} for n in missing]} if options else recipe
        results.append({**visible_recipe,'matched':have,'missing':missing,'score':score,'used_expiring':urgent,'reason':reason,'earliest':min((stock[n] for n in urgent),default=999)})
    if p['prioritize']: results.sort(key=lambda r:(r['earliest'],-r['score'],len(r['missing']),r['minutes'],r['id']))
    else: results.sort(key=lambda r:(-r['score'],len(r['missing']),r['minutes'],r['id']))
    return results
def recipe_status(recipe_id,items,prefs=None):
    return next((r for r in rank_recipes(items,{k:v for k,v in (prefs or {}).items() if k in ("prioritize","reminder_days")},include_unmatched=True) if r['id']==recipe_id),None)
