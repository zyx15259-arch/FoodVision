from datetime import date, datetime, timedelta
from pathlib import Path
import base64
import inspect
import html
import mimetypes
import json
import csv
from io import StringIO
from urllib.parse import urlparse
from collections import Counter
import streamlit as st
import database as db
from fresh_rank import recipes, BY_ID, DEFAULT, NEAR_DAYS, days_left, stock_index, rank_recipes, recipe_status, normalize_food
from fresh_scan import scan_component
from recipe_images import recipe_cover as original_cover
from tempfile import TemporaryDirectory

st.set_page_config(page_title='鲜享冰箱 · 食匣视界',page_icon='🥬',layout='wide',initial_sidebar_state='collapsed')
if '_demo_dir' not in st.session_state:
    st.session_state['_demo_dir'] = TemporaryDirectory(prefix='fridge-')
private_assets = Path(st.session_state['_demo_dir'].name)
def recipe_cover(recipe):
    result = original_cover(recipe, private_assets)
    return result if result[0] else original_cover(recipe)
db.init_db()
ASSETS=Path(__file__).resolve().parent/'assets'
NAV={'首页':'home','我的冰箱':'inventory','菜谱':'recipes','我的':'profile'}
s=st.session_state
s.setdefault('page','home')
s.setdefault('nav','首页')
s.setdefault('near_only',False)
s.setdefault('filter_category','全部')
s.setdefault('form_version',0)
s.setdefault('open_preferences',False)
# 两个入口共用一套界面样式。使用已有食材封面，页面不依赖外部图片服务。
@st.cache_data(show_spinner=False)
def theme_css(css_version, image_version):
    css = Path(__file__).with_name("ios.css").read_text(encoding="utf-8")
    cover = ASSETS / "harvest.webp"
    image = base64.b64encode(cover.read_bytes()).decode("ascii") if cover.is_file() else ""
    return css.replace("HARVEST_WEBP", image)

theme = Path(__file__).with_name("ios.css")
cover = ASSETS / "harvest.webp"
st.markdown("<style>" + theme_css(theme.stat().st_mtime_ns, cover.stat().st_mtime_ns if cover.is_file() else 0) + "</style>", unsafe_allow_html=True)

def go(page,nav=None,near=False,recipe_id=None):
    s.page=page
    s._return_to_top=True
    if nav: s.nav=nav
    elif page in NAV.values(): s.nav=next(k for k,v in NAV.items() if v==page)
    if page=='inventory':
        s.stock_mode=near if isinstance(near,str) else '临期' if near else '全部'
        s.filter_category='全部'
    if page=='detail':
        s.recipe_id=recipe_id
        s.detail_back=NAV.get(s.nav,'recipes')

def nav_changed():
    s.page=NAV[s.nav]
def flash(message):
    s.flash=message
    st.rerun()
@st.cache_data(show_spinner=False)
def image_data(path, mtime):
    p=Path(path)
    mime=mimetypes.guess_type(p.name)[0] or 'image/jpeg'
    return f'data:{mime};base64,'+base64.b64encode(p.read_bytes()).decode('ascii')

def picture(recipe, urgent=False):
    path,kind=recipe_cover(recipe)
    label='' if not path or kind=='菜谱参考图' else f'<span class="image-label">{html.escape(kind)}</span>'
    flag='<span class="urgent-tag">临期优先</span>' if urgent else ''
    if path:
        data=image_data(str(path),path.stat().st_mtime_ns)
        cls=' ingredient' if '· 食材示意' in kind else ''
        content=f'<img src="{data}" alt="{html.escape(recipe["name"]+" "+kind)}">'
    else:
        cls=''
        content=f'<div class="recipe-fallback">{ui_icon("dish",44)}<span>{html.escape(recipe["category"])}</span></div>'
    st.markdown(f'<div class="recipe-cover{cls}">{content}{label}{flag}</div>',unsafe_allow_html=True)
    if kind=='联网参考图' and path:
        try:
            credit=json.loads(path.with_suffix('.json').read_text(encoding='utf-8'))
            artist=html.escape(str(credit.get('artist','未标明')))
            lic=html.escape(str(credit.get('license','')))
            source=credit.get('source','')
            license_url=credit.get('license_url','')
            if urlparse(source).scheme=='https' and urlparse(source).hostname=='commons.wikimedia.org':
                link=f'<a href="{html.escape(source,quote=True)}" target="_blank" rel="noopener noreferrer">图片来源</a>'
                lic_html=f'<a href="{html.escape(license_url,quote=True)}" target="_blank" rel="noopener noreferrer">{lic}</a>' if urlparse(license_url).scheme=='https' else lic
                st.markdown(f'<small>{link} · {artist} · {lic_html} · 已缩放/裁切</small>',unsafe_allow_html=True)
        except (ValueError,OSError,TypeError): pass
def status_text(d):
    if d is None: return '日期待确认'
    if d<0: return f'已过期 {-d} 天'
    if d==0: return '今天到期'
    if d<=NEAR_DAYS: return f'{d} 天后到期'
    return f'剩余 {d} 天'
def favorite(rid):
    db.toggle_favorite(rid)
    s.toast='已加入收藏' if rid in db.favorite_ids() else '已取消收藏'
def card(r,prefix):
    with st.container(border=True,key="dish_"+prefix+r["id"]):
        picture(r,urgent=bool(r['used_expiring']) and db.load_preferences().get('prioritize',True))
        title=html.escape(r['name'])
        meta=html.escape(f"{r['minutes']} 分钟 · {r['category']} · {r['taste']}")
        score=max(0,min(100,round(r['score']*100)))
        have=html.escape('、'.join(r['matched']) or '无')
        missing=html.escape('、'.join(r['missing']) or '无')
        st.markdown(
            f'<div class="recipe-heading"><h3>{title}</h3><span class="match-pill">主料匹配 {score}%</span></div>'
            f'<div class="recipe-meta">{meta}</div>'
            f'<div class="match-track" role="progressbar" aria-label="主料匹配度" aria-valuenow="{score}" aria-valuemin="0" aria-valuemax="100"><div class="match-fill" style="width:{score}%"></div></div>'
            f'<div class="recipe-stock"><div><b>已有</b>{have}</div><div class="missing"><b>缺少</b>{missing}</div></div>',unsafe_allow_html=True)
        a,b=st.columns([3,2],gap='small')
        a.button('查看做法',key=prefix+'_detail_'+r['id'],on_click=go,args=('detail',None,False,r['id']),use_container_width=True,type='primary')
        b.button('♥ 已收藏' if r['id'] in favorites else '♡ 收藏',key=prefix+'_fav_'+r['id'],on_click=favorite,args=(r['id'],),use_container_width=True)
def photo_manager(rows):
    direct=sum(recipe_cover(r)[0] is not None for r in recipes)
    with st.expander(f'菜谱图片管理 · {direct}/{len(recipes)} 道已有图片'):
        st.caption('选择菜谱并上传对应图片。请使用本人拍摄或有使用许可的图片。联网自动下载的图片需人工核对后再使用。')
        choices={r['id']:r for r in recipes}
        selected=st.selectbox('选择需要配图的菜谱', list(choices), format_func=lambda i: choices[i]['name'], key='photo_recipe_id')
        upload=st.file_uploader('上传这道菜的图片', type=['jpg','jpeg','png','webp'], key='photo_upload')
        if st.button('保存菜谱图片', key='save_recipe_photo', disabled=upload is None):
            try:
                from PIL import Image, ImageOps
                from io import BytesIO
                image=ImageOps.exif_transpose(Image.open(BytesIO(upload.getvalue()))).convert('RGB')
                image.thumbnail((1600,1600))
                folder=private_assets/'recipes'
                folder.mkdir(parents=True, exist_ok=True)
                target=folder/(selected+'.webp')
                image.save(target, 'WEBP', quality=85)
                # Remove only the sidecar for this ID, so the verified upload is not blocked.
                target.with_suffix('.json').unlink(missing_ok=True)
                flash('图片已保存，请检查是否与菜谱对应。')
            except Exception as e:
                st.error(f'图片保存失败：{e}')
        st.caption('上传的配图仅在本次会话中可见。')
def grid(rows,prefix):
    for j in range(0,len(rows),3):
        for col,r in zip(st.columns(3),rows[j:j+3]):
            with col: card(r,prefix)
# 首页线性图标
def ui_icon(name, size=24):
    paths={
        'bell':'<path d="M4 17h16l-2-4V9a6 6 0 0 0-12 0v4zM10 20q2 3 4 0"/>',
        'photo':'<rect x="3" y="3" width="18" height="18" rx="4"/><circle cx="9" cy="9" r="1.5"/><path d="m4 18 5-5 3 3 4-5 5 5"/>',
        'backup':'<path d="M5 14H3v6h18v-6h-2M12 3v12m-4-4 4 4 4-4"/>',
        'dish':'<path d="M2 18h20M4 15a8 8 0 1 1 16 0H4ZM12 7V4m-1 0h2"/>',
        'fruit':'<path d="M12 9C4 3 1 12 6 19c2 3 4 1 6 1s4 2 6-1c5-7 2-16-6-10Zm0 0Q11 3 17 3Q17 8 12 9Zm0 0-3-5"/>',
        'egg':'<path d="M19 14a7 7 0 0 1-14 0C5 10 9 3 12 3s7 7 7 11Zm-11 0q0 3 3 4"/>',
        'milk':'<path d="M7 3h10v3l2 5v10H5V11l2-5zM7 6h10M5 11h14m-5 0v10"/>',
        'bowl':'<path d="M2 12h20a10 10 0 0 1-20 0Zm5-4q-2-2 0-4m5 4q-2-2 0-5m5 5q-2-2 0-4"/>',
        'leaf':'<path d="M20 3C8 3 3 8 5 15c2 6 12 6 15-12Z"/><path d="M3 21c3-6 7-10 13-14"/>',
        'user':'<circle cx="12" cy="7" r="4"/><path d="M4 22v-2a8 8 0 0 1 16 0v2"/>',
        'fridge':'<rect x="5" y="2" width="14" height="20" rx="2"/><path d="M5 10h14M9 6v1M9 14v4"/>',
        'calendar':'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 2v6M17 2v6M3 10h18"/>',
        'camera':'<path d="M3 7h4l2-3h6l2 3h4v13H3z"/><circle cx="12" cy="13" r="4"/>',
        'spark':'<path d="m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z"/>',
        'alert':'<path d="M12 3 2 21h20L12 3zM12 9v5M12 17v1"/>',
    }
    return f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{paths[name]}</svg>'

def tool_heading(icon,title):
    st.markdown(f'<div class="kitchen-tool-head"><span class="summary-icon">{ui_icon(icon,21)}</span><b>{title}</b></div>',unsafe_allow_html=True)

def show_home():
    now=datetime.now()
    greet='早上好' if now.hour<11 else '中午好' if now.hour<14 else '下午好' if now.hour<19 else '晚上好'
    weekday='一二三四五六日'[now.weekday()]
    st.markdown(
        '<section class="home-intro"><div>'
        f'<h1>{greet}，今天吃点什么？</h1></div>'
        f'<div class="date-pill">{ui_icon("calendar",17)} {now.month}月{now.day}日　星期{weekday}</div></section>',
        unsafe_allow_html=True)
    left,right=st.columns([1.6,1],gap='small')
    with left:
        with st.container(key='home_hero'):
            st.markdown(
                '<div class="hero-copy">'
                '<h2>拍照识别食材</h2><p>拍照或上传图片，核对后入库。</p></div>',
                unsafe_allow_html=True)
            st.button('开始识别',icon=':material/photo_camera:', key='home_scan', on_click=go, args=('scan','首页'))
    with right:
        with st.container(key='home_summary'):
            title,link=st.columns([1.3,1],gap='small',vertical_alignment='center')
            title.markdown(f'<div class="summary-title"><span class="summary-icon">{ui_icon("fridge",22)}</span><b>冰箱概况</b></div>',unsafe_allow_html=True)
            link.button('查看库存 ›',key='home_inventory',on_click=go,args=('inventory',))
            with st.container(key='numbers'):
                for col,(label,group) in zip(st.columns(len(states)),states.items()):
                    col.button(f"**{len(group)}**  "+chr(10)+label,key='stat_'+label,on_click=go,args=('inventory','我的冰箱',label),use_container_width=True)
            total=max(len(items),1)
            bars=''.join(f'<span style="width:{100*len(group)/total}%"></span>' for group in states.values())
            st.markdown(f'<div class="freshbar">{bars}</div>',unsafe_allow_html=True)
            msg=f'{len(expired)} 项已过期，请检查处理' if expired else f'{len(near)} 项临期，建议优先使用' if near else '暂无临期或过期提醒'
            st.markdown(f'<div class="fresh-note">{ui_icon("alert" if near or expired else "leaf")} {msg}</div>',unsafe_allow_html=True)
    a,b=st.columns([3,1],vertical_alignment='center')
    a.subheader('今日推荐')
    b.button('全部菜谱  ›',key='all_recipes',on_click=go,args=('recipes',))
    rows=recommend(prefs)[:3]
    if rows: grid(rows,'home')
    else: st.info('当前库存与推荐条件没有匹配菜谱。添加食材或调整推荐设置。')

def parse_date(v,default):
    try: return date.fromisoformat(str(v)[:10])
    except (ValueError,TypeError): return default

def manual_form():
    with st.expander('＋ 手动添加食材'):
        with st.form('manual_add',clear_on_submit=True):
            name=st.text_input('食材名称')
            a,b,c=st.columns(3)
            qty=a.number_input('数量',min_value=0.1,value=1.0,step=0.5)
            unit=b.selectbox('单位',db.UNITS)
            category=c.selectbox('分类（自动按名称判断）',['自动']+db.CATEGORIES)
            a,b=st.columns(2)
            purchase=a.date_input('购买日期',date.today())
            expiry=b.date_input('到期日期',date.today()+timedelta(days=3))
            if st.form_submit_button('添加到冰箱',type='primary'):
                if not name.strip() or expiry<purchase: st.error('请填写名称，且到期日期不能早于购买日期。')
                else:
                    db.add_food(normalize_food(name),qty,purchase,expiry,None if category=='自动' else category,unit)
                    flash('食材已加入冰箱。')
def inventory_row(i):
    d=days_left(i)
    tone='unknown' if d is None else 'red' if d<2 else 'yellow' if d<5 else 'green'
    status='日期待确认' if d is None else status_text(d) if d<=0 else f'{d} 天后到期' if d<5 else f'剩余 {d} 天'
    name=html.escape(str(i['name']))
    category=html.escape(str(i.get('category') or '其他'))
    unit=html.escape(str(i['unit']))
    symbol={'蔬菜':'leaf','水果':'fruit','乳制品':'milk','蛋类':'egg','主食':'bowl'}.get(category,'dish')
    st.markdown(f'<div class="food-card-head"><span class="food-symbol {symbol}">{ui_icon(symbol,24)}</span><div class="food-copy"><div class="food-cat">{category}</div><span class="food-name">{name}</span><span class="food-qty">{float(i["quantity"]):g} {unit}</span></div><span class="food-badge {tone}">{html.escape(status)}</span></div><div class="food-footer-rule"></div>',unsafe_allow_html=True)
    a,edit_col,delete_col=st.columns([3,1.2,1.2],gap='small',vertical_alignment='center')
    a.markdown(f'<p class="food-date">到期 {html.escape(str(i.get("expiry_date") or "待确认"))}</p>',unsafe_allow_html=True)
    with edit_col.popover('编辑',use_container_width=True):
        with st.form(f"edit_{i['id']}"):
            name=st.text_input('食材名称',i['name'])
            qty=st.number_input('数量',min_value=0.1,value=max(0.1,float(i['quantity'])),step=0.5)
            unit=st.selectbox('单位',db.UNITS,index=db.UNITS.index(i['unit']) if i['unit'] in db.UNITS else 0)
            category=st.selectbox('类别',db.CATEGORIES,index=db.CATEGORIES.index(i['category']) if i['category'] in db.CATEGORIES else len(db.CATEGORIES)-1)
            purchase=st.date_input('购买日期',parse_date(i['purchase_date'],date.today()))
            expiry=st.date_input('到期日期',parse_date(i['expiry_date'],date.today()))
            if st.form_submit_button('保存修改'):
                if name.strip() and expiry>=purchase:
                    db.update_food(i['id'],normalize_food(name),qty,purchase,expiry,category,unit);flash('已保存修改。')
                else: st.error('请检查名称和日期。')
    with delete_col.popover('删除',use_container_width=True):
        confirm=st.checkbox('确认删除此条记录',key=f"del_confirm_{i['id']}")
        if st.button('删除食材',key=f"del_{i['id']}",disabled=not confirm):
            db.delete_food(i['id']);s.undo_item=i;flash('已删除食材。')
def show_inventory():
    a,b=st.columns([3,1],vertical_alignment='center');a.title('我的冰箱')
    a.caption(f'{len(items)} 项食材 · 按到期时间排序')
    b.button('拍照识别',icon=':material/photo_camera:',on_click=go,args=('scan','我的冰箱'),type='primary')
    if s.get('undo_item'):
        i=s.undo_item
        if st.button('撤销上次删除 · '+i['name']):
            db.add_food(*(i[k] for k in ('name','quantity','purchase_date','expiry_date','category','unit')))
            s.pop('undo_item');flash('已恢复食材。')
    manual_form()
    mode=st.radio('库存状态',['全部',*states],key='stock_mode',horizontal=True)
    st.radio('食材分类',['全部']+db.CATEGORIES,horizontal=True,key='filter_category')
    selected=[i for i in states.get(mode,items) if s.filter_category=='全部' or i['category']==s.filter_category]
    if mode=='已过期':st.caption('已过期食材不参与推荐。')
    if not selected: st.info('暂无符合条件的食材。')
    # 全部食材跨类别按到期日排序，无法识别日期的记录放在最后。
    def expiry_sort_key(item):
        remaining = days_left(item)
        return (remaining is None, remaining if remaining is not None else 0,
                str(item.get('name', '')), item.get('id', 0))
    ordered = sorted(selected, key=expiry_sort_key)
    for index in range(0, len(ordered), 2):
        cols = st.columns(2)
        for col, item in zip(cols, ordered[index:index + 2]):
            with col:
                with st.container(border=True,key=f'food_card_{item["id"]}'):
                    inventory_row(item)
def get_reminder_days():
    try: return max(1,min(14,int(db.load_preferences().get('reminder_days',NEAR_DAYS))))
    except (ValueError,TypeError): return NEAR_DAYS

def recommend(p):
    rows=rank_recipes(items,p)
    rows.sort(key=lambda r: (r['earliest'] if p['prioritize'] else 0,-r['score'],len(r['missing']),recipe_cover(r)[0] is None,r['minutes']))
    return rows

def reset():
    db.save_preferences({**prefs,**DEFAULT})
    s.form_version+=1

def show_recipes():
    st.title('菜谱推荐')
    p=prefs.copy()
    with st.container(key='recipe_settings',border=True):
        cols=st.columns(4)
        for col,k,title,options in zip(cols,['category','minutes','taste','prioritize'],['菜品类型','烹饪时间','口味偏好','推荐策略'],[['全部']+sorted({r['category'] for r in recipes}),[0,10,15,20,30,45,60],['不限']+sorted({r['taste'] for r in recipes}),[True,False]]):
            def label(v,field=k):
                if field=='prioritize': return '临期食材优先' if v else '匹配度优先'
                if field=='minutes':return f'{v} 分钟内' if v else '不限'
                return v
            p[k]=col.selectbox(title,options,index=options.index(p[k]) if p[k] in options else 0,format_func=label,key=k+str(s.form_version))
        a,b,c=st.columns([2,3,1])
        with a.popover('更多筛选'):
            p['min_score']=st.slider('最低匹配度',0,100,int(p['min_score']))
            p['max_missing']=st.number_input('最多缺少主料种数',0,99,int(p['max_missing']))
            av=sorted(stock_index(items))
            p['target_foods']=st.multiselect('指定食材',av,default=[n for n in p['target_foods'] if n in av])
        b.caption('按主料种类计算匹配度，请另行核对用量。')
        c.button('重置',on_click=reset)
    if p!=prefs:db.save_preferences(p)
    rows=recommend(p)
    st.subheader(f'推荐菜谱 · {len(rows)} 道')
    if not rows: st.info('请补充未过期食材或放宽筛选条件。')
    grid(rows[:s.get('limit',6)],'list')
    if len(rows)>s.get('limit',6) and st.button('加载更多'):
        s.limit=s.get('limit',6)+6
        st.rerun()

def inventory_csv(rows):
    buf=StringIO()
    writer=csv.writer(buf)
    writer.writerow(['食材名称','数量','单位','分类','购买日期','到期日期'])
    for item in rows:
        values=[item.get(k,'') for k in ('name','quantity','unit','category','purchase_date','expiry_date')]
        # 防止表格软件执行用户录入的公式
        writer.writerow(["'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v for v in values])
    return buf.getvalue().encode('utf-8-sig')

def show_profile():
    st.markdown('<div class="page-intro"><h1>我的厨房</h1></div>',unsafe_allow_html=True)
    with st.container(key='kitchen_stats',border=True):
        for col,(label,value) in zip(st.columns(4),[('库存记录',len(items)),('即将到期',len(near)),('已过期',len(expired)),('收藏菜谱',len(favorites))]):
            col.metric(label,value)
    st.subheader('厨房管理')
    a,b=st.columns(2)
    with a.container(border=True,key='tool_diet'):
        tool_heading('spark','饮食偏好')
        st.button('设置口味与时间 ›',on_click=go,args=('recipes',))
    with b.container(border=True,key='tool_notice'):
        tool_heading('bell','新鲜提醒')
        with st.expander('临期提醒设置'):
            st.caption('调整首页和冰箱列表的临期提醒范围。卡片仍按少于 2 天红色、2–4 天黄色、5 天及以上绿色展示；已过期始终为红色。临期优先推荐也使用此提醒范围。')
            with st.form('reminder_settings'):
                days=st.number_input('提前几天提醒（含今天）',min_value=1,max_value=14,value=reminder_days,step=1)
                if st.form_submit_button('保存提醒设置',type='primary'):
                    db.save_preferences({**db.load_preferences(),'reminder_days':int(days)})
                    flash('临期提醒设置已保存。')
    a,b=st.columns(2)
    with a.container(border=True,key='tool_art'):
        tool_heading('photo','菜谱配图')
        photo_manager(recipes)
    with b.container(border=True,key='tool_data'):
        tool_heading('backup','数据备份')
        with st.expander('库存数据管理'):
            st.caption('导出库存表或完整数据快照。下载备份不会删除或改变当前库存。')
            st.download_button('导出库存 CSV',inventory_csv(items),file_name=f'FoodVision_库存_{date.today().isoformat()}.csv',mime='text/csv',key='export_inventory')
            snapshot={'version':1,'exported_at':datetime.now().isoformat(),'inventory':items,'favorites':favorites,'preferences':db.load_preferences()}
            st.download_button('下载数据备份 JSON',json.dumps(snapshot,ensure_ascii=False,indent=2),file_name=f'FoodVision_备份_{date.today().isoformat()}.json',mime='application/json',key='export_backup')
    st.subheader(f'收藏菜谱 · {len(favorites)} 道')
    rows=[recipe_status(id_,items,prefs) for id_ in favorites if id_ in BY_ID]
    rows=[r for r in rows if r is not None]
    if not rows:
        st.info('还没有收藏，遇到想做的菜就点一下爱心。')
        st.button('去看菜谱 →',on_click=go,args=('recipes',),type='primary')
    for r in rows:
        with st.container(key=f'favorite_row_{r["id"]}',border=True):
            a,b,c=st.columns([1,3,1.5],vertical_alignment='center')
            path,kind=recipe_cover(r)
            if path:
                data=image_data(str(path),path.stat().st_mtime_ns)
                a.markdown(f'<img class="favorite-thumb" src="{data}" alt="{html.escape(r["name"]+" "+kind)}">',unsafe_allow_html=True)
            else:
                a.markdown('<div class="favorite-placeholder">餐桌灵感</div>',unsafe_allow_html=True)
            b.markdown(f'<div class="favorite-title">{html.escape(r["name"])}</div><div class="favorite-meta">{r["minutes"]} 分钟 · {html.escape(r["category"])} · {html.escape(r["taste"])}</div><span class="match-pill">{round(r["score"]*100)}% 匹配</span>',unsafe_allow_html=True)
            c.button('查看做法',key=f'profile_detail_{r["id"]}',on_click=go,args=('detail',None,False,r['id']),use_container_width=True,type='primary')
            c.button('取消收藏',key=f'profile_unfav_{r["id"]}',on_click=favorite,args=(r['id'],),use_container_width=True)

def show_detail():
    r=recipe_status(s.get('recipe_id'),items,prefs)
    st.button('‹ 返回',key='back_detail',on_click=go,args=(s.get('detail_back','recipes'),))
    if not r: st.warning('菜谱不存在。');return
    st.title(r['name'])
    a,b=st.columns([1,1.35],gap='medium')
    with a.container(key='detail_picture'):
        picture(r,urgent=bool(r['used_expiring']) and db.load_preferences().get('prioritize',True))
        st.button('♥ 取消收藏' if r['id'] in favorites else '♡ 收藏菜谱',key='detail_fav',on_click=favorite,args=(r['id'],))
    with b.container(key='detail_info'):
        st.caption(f"参考用时 {r['minutes']} 分钟 · {r['category']} · {r['taste']} · 约 {r['servings']} 人份")
        st.write(r['description'])
        st.progress(r['score'],text=f"主料匹配度 {r['score']:.0%}")
        st.subheader('食材清单')
        for ing in r['ingredients']:
            n=normalize_food(ing['name'])
            st.write(('✓ 已有 · ' if n in r['matched'] else '○ 缺少 · ')+n+'　'+ing['amount'])
        st.caption(r['seasoning_note'])
        st.caption('份量与时间为参考值，库存种类匹配不代表库存量足够。食材质量仍需实际检查。')
    with st.container(key='detail_steps'):
        st.subheader('烹饪步骤')
        for j,step in enumerate(r['steps'],1):
            st.markdown(f'<div class="cooking-step"><span>{j}</span><div>{html.escape(str(step))}</div></div>',unsafe_allow_html=True)

items=db.get_items()
reminder_days=get_reminder_days()
near=[i for i in items if (d:=days_left(i)) is not None and 0<=d<=reminder_days]
expired=[i for i in items if (d:=days_left(i)) is not None and d<0]
prefs={**DEFAULT,**db.load_preferences(),'reminder_days':reminder_days}
states={'正常':[i for i in items if (days_left(i) or 0)>reminder_days],'临期':near,'已过期':expired}
unknown=[i for i in items if days_left(i) is None]
if unknown:states['日期待确认']=unknown
favorites=db.favorite_ids()
if s.get('toast'): st.toast(s.pop('toast'))
with st.container(key='brand_bar'):
    a,b,c=st.columns([6,1,1.6],gap='small',vertical_alignment='center')
    a.markdown(f'<div class="brand-lockup"><span class="brand-icon">{ui_icon("leaf",25)}</span>'
               '<div><b>鲜享冰箱</b></div></div>',unsafe_allow_html=True)
    b.button(str(len(near)+len(expired)) if near or expired else '提醒',icon=':material/notifications:',key='alerts',on_click=go,args=('inventory','我的冰箱','已过期' if expired else '临期'))
    c.button('我的厨房',icon=':material/account_circle:',key='top_profile',on_click=go,args=('profile',))
if s.get('flash'): st.success(s.pop('flash'))
if s.get('review_saved'):
    st.success(s.pop('review_saved'))
if s.page=='home':
    show_home()
    st.caption('体验版 · 库存、收藏和上传的配图仅在本次会话中保留。刷新网页可能重置。')
elif s.page=='inventory':show_inventory()
elif s.page=='recipes':show_recipes()
elif s.page=='profile':show_profile()
elif s.page=='detail':show_detail()
elif s.page=='scan':
    st.button('‹ 返回冰箱',key='back_scan',on_click=go,args=('inventory',))
    with st.container(key='scan_page'):
        scan_component()
    if not s.get('just_saved'): manual_form()
with st.container(key='nav_bar'):
    nav_cols = st.columns(4, gap='small')
    for col, (label, page) in zip(nav_cols, NAV.items()):
        col.button(
            label,
            key=f'bottom_nav_{page}',
            type='primary' if s.nav == label else 'secondary',
            use_container_width=True,
            on_click=go,
            args=(page,),
        )

# 切换页面时回到顶部。筛选、收藏和编辑时保留滚动位置。
if s.pop('_return_to_top', False) and 'unsafe_allow_javascript' in inspect.signature(st.html).parameters:
    st.html(
        """<script>
        requestAnimationFrame(() => {
            const main = document.querySelector('[data-testid="stMain"]');
            if (main) main.scrollTop = 0;
        });
        </script>""",
        unsafe_allow_javascript=True,
    )