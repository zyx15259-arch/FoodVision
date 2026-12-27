from pathlib import Path
from io import BytesIO
from datetime import date,timedelta
import base64, hashlib
import streamlit as st
from PIL import Image,ImageDraw,ImageOps
import database as db
from fresh_rank import normalize_food

ROOT=Path(__file__).resolve().parent
LABELS=dict(zip('apple banana broccoli carrot chinese_cabbage cucumber egg eggplant garlic grape orange pineapple potato sausage shiitake strawberry tomato'.split(),
                '苹果 香蕉 西兰花 胡萝卜 白菜 黄瓜 鸡蛋 茄子 大蒜 葡萄 橙子 菠萝 土豆 香肠 香菇 草莓 西红柿'.split()))

def group_boxes(boxes):
    groups={}
    for number,(label,score,rect) in enumerate(boxes,1):
        name=normalize_food(LABELS.get(label.lower().strip().replace(' ','_'),label))
        groups.setdefault(name,[]).append((number,score,rect))
    return groups

@st.cache_resource(show_spinner=False)
def detector(path,mtime):
    from ultralytics import YOLO
    return YOLO(path)

def detect(image,path):
    model=detector(str(path),path.stat().st_mtime_ns)
    result=model.predict(image,conf=.25,verbose=False)[0]
    return group_boxes((result.names[int(b.cls.item())],float(b.conf.item()),b.xyxy[0].tolist()) for b in result.boxes)

def preview(image,groups,focus):
    out=image.copy()
    draw=ImageDraw.Draw(out)
    w=max(2,out.width//220)
    for name,boxes in groups.items():
        for number,score,rect in boxes:
            if focus=='原图': continue
            active=focus in ('全部',name)
            color=('#237b49' if score>=.85 else '#c78112' if score>=.6 else '#bd4234') if active else '#999999'
            draw.rectangle(rect,outline=color,width=w if active else 1)
            if active:
                draw.text((rect[0]+2,rect[1]+2),str(number),fill='white',stroke_width=2,stroke_fill=color,font_size=max(14,w*4))
    return out

def scan_component():
    s=st.session_state
    st.title('拍照识别食材')
    steps=st.empty()
    def stage(k):
        steps.markdown('<div class="steps">'+''.join(f'<span class="{"current" if i==k else ""}">{"✓" if i<k else i+1}　{n}</span>' for i,n in enumerate(['上传照片','智能识别','核对结果','确认入库']))+'</div>',unsafe_allow_html=True)
    stage(0)
    preferred=ROOT / 'models' / 'foodvision17_best.pt'
    models=sorted(set([*ROOT.glob('models/**/*.pt'),*ROOT.glob('*.pt')]),
                  key=lambda p:(p != preferred, str(p).lower()))
    with st.expander('识别信息与拍摄建议'):
        path=st.selectbox('选择本机模型',models,index=0,format_func=lambda p:str(p.relative_to(ROOT)),key='foodvision17_model_choice') if models else None
        if preferred.exists() and path != preferred:
            st.warning('当前选择的不是 foodvision17_best.pt，请核对。')
        st.caption('尽量保持光线均匀，减少遮挡。分数表示模型判断的置信度，低于 85% 的结果建议重点核对。')
    if not models: st.warning('未找到权重，请将训练好的 best.pt 放到项目的 models 文件夹。也可以手动添加。')
    elif not preferred.exists(): st.warning('未找到 models/foodvision17_best.pt，请检查当前选择的模型。')
    elif path.name=='yolov8n.pt': st.warning('当前是通用模型，可能识别出非食材，请核对后再保存。')
    key=s.setdefault('photo_version',0)
    if s.get('just_saved'):
        stage(3)
        st.success(s.just_saved)
        if st.button('继续识别'): s.pop('just_saved');st.rerun()
        return
    with st.container(key='camera_panel'):
        st.subheader('拍一拍，看看冰箱里有什么')
        source=st.radio('照片来源',['从相册选择','摄像头拍照'],horizontal=True,label_visibility='collapsed',key=f'source{key}')
        file=st.file_uploader('选择照片',type=['jpg','jpeg','png','webp'],key=f'file{key}') if source=='从相册选择' else st.camera_input('拍摄照片',key=f'camera{key}')
    if not file:return
    raw=file.getvalue()
    try:
        image=ImageOps.exif_transpose(Image.open(BytesIO(raw))).convert('RGB')
        image.thumbnail((1800,1800))
    except Exception:
        st.error('照片无法读取，请换一张。');return
    token=hashlib.sha256(raw+str(path).encode()).hexdigest()
    if s.get('scan_token')!=token:
        s.scan_token=token
        s.pop('detected',None)
    if st.button('重新识别' if 'detected' in s else '开始识别',type='primary',disabled=not path,icon=':material/document_scanner:'):
        stage(1)
        holder=st.empty()
        buf=BytesIO()
        image.save(buf,'JPEG')
        holder.markdown('<div class="scanner"><img src="data:image/jpeg;base64,'+base64.b64encode(buf.getvalue()).decode()+'"></div>',unsafe_allow_html=True)
        try:
            with st.spinner('正在识别食材…'):
                s.detected=detect(image,path)
                s.batch=s.get('batch',0)+1
        except Exception as e:
            s.pop('detected',None);st.error(f'识别失败，请检查模型与依赖。{e}')
        finally: holder.empty()
        stage(0)
    if 'detected' not in s:
        st.image(image,width=340);return
    stage(2)
    groups=s.detected
    batch=s.batch
    left,right=st.columns([1.05,1])
    with left:
        focus=st.selectbox('高亮食材',['全部','原图',*groups],key=f'focus{batch}')
        st.image(preview(image,groups,focus),use_container_width=True)
        st.caption('编号与右侧或下方清单对应。切换食材可突出显示相应检测框。')
    with right:
        if not groups: st.info('暂未检测到食材，可补录或重新拍摄。')
        else: st.subheader(f'识别到 {len(groups)} 种食材')
        extra=st.number_input('手动补录几种',0,20,0,key=f'add{batch}')
        rows=[]
        for j,(name,boxes) in enumerate([*groups.items(),*([('',[])]*extra)]):
            k=f'review{batch}_{j}'
            with st.container(border=True,key=k):
                if boxes:
                    scores=[x[1] for x in boxes]
                    low=min(scores)
                    span=f'{low:.1%}'+(f' – {max(scores):.1%}' if len(scores)>1 else '')
                    st.text(name+'　'+span)
                    st.caption('检测框 '+', '.join(str(x[0]) for x in boxes))
                    if low<.85:st.warning('请重点核对 '+', '.join('#'+str(i) for i,c,_ in boxes if c<.85))
                    if st.checkbox('排除这组误报',key=k+'skip'): continue
                a,b=st.columns([2,1])
                n=a.text_input('名称',name,key=k+'n').strip()
                q=b.number_input('数量',min_value=.1,value=float(len(boxes) or 1),step=1.,key=k+'q')
                a,b=st.columns(2)
                u=a.selectbox('单位',db.UNITS,key=k+'u')
                c=b.selectbox('分类',['自动',*db.CATEGORIES],key=k+'c')
                exp=st.date_input('预计到期日（请核对）',date.today()+timedelta(days=3),min_value=date.today(),key=k+'d')
                rows.append((normalize_food(n),q,date.today(),exp,None if c=='自动' else c,u))
        if st.button('确认入库',type='primary',disabled=not rows,use_container_width=True):
            if not all(r[0] for r in rows):st.error('请填写所有保留项的名称。');return
            db.add_food_batch(rows)
            s.just_saved=f'已添加 {len(rows)} 项库存'
            s.photo_version+=1
            s.pop('detected',None)
            st.rerun()
