import os
import io
import shutil
import json
import bcrypt
from datetime import datetime
from typing import Optional, List
import qrcode
from fastapi.responses import StreamingResponse
import qrcode
from io import BytesIO
import base64

from sqlalchemy import func
from datetime import datetime, timedelta


# --- FastAPI & Web Tools ---
from fastapi import FastAPI, HTTPException, Depends, Request, Form, UploadFile, File, Response
from fastapi.responses import HTMLResponse, StreamingResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles

# --- Database & Models ---
from sqlmodel import SQLModel, Field, create_engine, Session, select, desc

# app.mount("/static", StaticFiles(directory="static"), name="static")


# ==========================================
# 1. Configuration & Security Helpers
# ==========================================
app = FastAPI(title="MiniMart System")

def get_password_hash(password: str):
    pwd_bytes = password.encode('utf-8')
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode('utf-8')

def verify_password(plain_password: str, hashed_password: str):
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

UPLOAD_DIR = "static/products"
os.makedirs(UPLOAD_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

sqlite_url = "sqlite:///database.db"
engine = create_engine(sqlite_url, connect_args={"check_same_thread": False})

def get_db():
    with Session(engine) as session:
        yield session

# ຟັງຊັນສ້າງ QR Code ທີ່ມີຂໍ້ມູນການຊຳລະເງິນ
def generate_lao_qr(amount: float):
    # ຮູບແບບຂໍ້ມູນຊຳລະເງິນ (ຕົວຢ່າງ: ຂໍ້ມູນບັນຊີ ຫຼື Link ຊຳລະ)
    payment_data = f"LaoQR:Amount={amount}:Account=YOUR_ACCOUNT_NUMBER"
    
    qr = qrcode.QRCode(box_size=10, border=2)
    qr.add_data(payment_data)
    qr.make(fit=True)
    
    img = qr.make_image(fill_color="black", back_color="white")
    
    # ແປງຮູບເປັນ Base64 ເພື່ອສົ່ງໄປສະແດງໃນ HTML ໂດຍກົງ
    buffered = BytesIO()
    img.save(buffered, format="PNG")
    img_str = base64.b64encode(buffered.getvalue()).decode()
    return f"data:image/png;base64,{img_str}"

def get_bcel_qr(amount: float):
    # ສ້າງຂໍ້ຄວາມສຳລັບ QR (ຕົວຢ່າງ: ຂໍ້ມູນການຊຳລະເງິນ)
    payment_info = f"https://laoqr.com/pay?amount={amount}&acc=YOUR_ACC_HERE"
    
    qr = qrcode.make(payment_info)
    buffered = BytesIO()
    qr.save(buffered, format="PNG")
    
    # ແປງເປັນ Base64 ເພື່ອສົ່ງໄປ HTML
    img_str = base64.b64encode(buffered.getvalue()).decode()
    return f"data:image/png;base64,{img_str}"


@app.get("/generate-qr/{amount}")
def generate_qr(amount: int):
    # ສ້າງ string ຕາມຮູບແບບທີ່ BCEL One ຮອງຮັບ (ຖ້າມີ)
    qr_data = f"Pay Amount: {amount} LAK" 
    
    img = qrcode.make(qr_data)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    
    return StreamingResponse(buf, media_type="image/png")



@app.post("/void-sale/{sale_id}")
def void_sale(sale_id: int, db: Session = Depends(get_db)):
    # 1. ຊອກຫາລາຍການຂາຍທີ່ຕ້ອງການຍົກເລີກ
    sale = db.get(SaleRecord, sale_id)
    if not sale:
        return RedirectResponse(url="/sales-history", status_code=303)

    # 2. ເອົາຈຳນວນສິນຄ້າທີ່ຂາຍໄປ ຄືນເຂົ້າສາງ (Stock)
    product = db.get(Product, sale.product_id)
    if product:
        product.stock += sale.quantity
        db.add(product)

    # 3. ລຶບລາຍການຂາຍນີ້ອອກຈາກຖານຂໍ້ມູນ
    db.delete(sale)
    db.commit()
    
    return RedirectResponse(url="/sales-history", status_code=303)

# ==========================================
# 2. Database Models
# ==========================================
class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(unique=True)
    hashed_password: str
    role: str = Field(default="staff")

class Product(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    cost_price: float
    sale_price: float
    stock: int
    image_path: Optional[str] = Field(default="default.png")

class SaleRecord(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    product_id: int
    product_name: str
    quantity: int
    total_price: float
    profit: float
    timestamp: datetime = Field(default_factory=datetime.now)

# --- 🚀 ບັດນີ້ກວດສອບຍໍ້ໜ້າສ່ວນນີ້ໃຫ້ດີ ---
@app.on_event("startup")
def on_startup():
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        # ສ້າງ Admin ເບື້ອງຕົ້ນ
        admin_exists = session.exec(select(User).where(User.username == "admin")).first()
        if not admin_exists:
            hashed_pwd = get_password_hash("admin123")
            session.add(User(username="admin", hashed_password=hashed_pwd, role="admin"))
            session.commit()

# ==========================================
# 3. Authentication & User Management
# ==========================================
@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.post("/login")
async def login(response: Response, username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.exec(select(User).where(User.username == username)).first()
    if not user or not verify_password(password, user.hashed_password):
        return templates.TemplateResponse("login.html", {"request": {}, "error": "ຊື່ ຫຼື ລະຫັດຜ່ານບໍ່ຖືກຕ້ອງ"})
    
    response = RedirectResponse(url="/", status_code=303)
    response.set_cookie(key="user_role", value=user.role)
    response.set_cookie(key="user_name", value=user.username)
    return response

@app.get("/logout")
def logout():
    response = RedirectResponse(url="/login")
    response.delete_cookie("user_role")
    response.delete_cookie("user_name")
    return response

@app.get("/users", response_class=HTMLResponse)
def manage_users(request: Request, db: Session = Depends(get_db)):
    if request.cookies.get("user_role") != "admin":
        return RedirectResponse(url="/sell")
    users = db.exec(select(User)).all()
    return templates.TemplateResponse("users.html", {"request": request, "users": users})

@app.post("/add-user")
async def add_user(username: str = Form(...), password: str = Form(...), role: str = Form(...), db: Session = Depends(get_db)):
    db.add(User(username=username, hashed_password=get_password_hash(password), role=role))
    db.commit()
    return RedirectResponse(url="/users", status_code=303)

@app.post("/delete-user/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user and user.username != "admin":
        db.delete(user)
        db.commit()
    return RedirectResponse(url="/users", status_code=303)

# ==========================================
# 4. Sales & Products
# ==========================================
@app.get("/", response_class=HTMLResponse)
def read_dashboard(request: Request, db: Session = Depends(get_db)):
    if request.cookies.get("user_role") != "admin":
        return RedirectResponse(url="/sell")
    sales = db.exec(select(SaleRecord)).all()
    return templates.TemplateResponse("index.html", {
        "request": request, "revenue": sum(s.total_price for s in sales),
        "profit": sum(s.profit for s in sales), "sales_count": len(sales),
        "low_stock": db.exec(select(Product).where(Product.stock < 10)).all(),
        "recent_sales": db.exec(select(SaleRecord).order_by(desc(SaleRecord.timestamp)).limit(5)).all()
    })

@app.get("/sell", response_class=HTMLResponse)
def sell_page(request: Request, db: Session = Depends(get_db)):
    if not request.cookies.get("user_name"):
        return RedirectResponse(url="/login")
    products = db.exec(select(Product)).all()
    return templates.TemplateResponse("sell.html", {"request": request, "products": products})

@app.post("/complete-sale")
async def complete_sale(request: Request, db: Session = Depends(get_db)):
    cart_data = await request.json()
    for item in cart_data:
        product = db.get(Product, int(item['id']))
        if product and product.stock >= item['qty']:
            product.stock -= item['qty']
            db.add(SaleRecord(
                product_id=product.id, product_name=product.name,
                quantity=item['qty'], total_price=product.sale_price * item['qty'],
                profit=(product.sale_price - product.cost_price) * item['qty']
            ))
            db.add(product)
    db.commit()
    return {"status": "success"}

@app.get("/products", response_class=HTMLResponse)
def manage_products(request: Request, db: Session = Depends(get_db)):
    if request.cookies.get("user_role") != "admin":
        return RedirectResponse(url="/sell")
    products = db.exec(select(Product)).all()
    return templates.TemplateResponse("products.html", {"request": request, "products": products})

@app.get("/add-product", response_class=HTMLResponse)
def add_product_page(request: Request):
    if request.cookies.get("user_role") != "admin":
        return RedirectResponse(url="/sell")
    return templates.TemplateResponse("add_product.html", {"request": request})

@app.post("/add-product")
async def add_product(name: str=Form(...), cost_price: float=Form(...), sale_price: float=Form(...), stock: int=Form(...), image: UploadFile=File(None), db: Session=Depends(get_db)):
    filename = "default.png"
    if image and image.filename:
        filename = f"{datetime.now().timestamp()}_{image.filename}"
        with open(os.path.join(UPLOAD_DIR, filename), "wb") as buffer:
            shutil.copyfileobj(image.file, buffer)
    db.add(Product(name=name, cost_price=cost_price, sale_price=sale_price, stock=stock, image_path=filename))
    db.commit()
    return RedirectResponse(url="/products", status_code=303)

@app.get("/users", response_class=HTMLResponse)
def manage_users(request: Request, db: Session = Depends(get_db)):
    # ກວດສອບວ່າແມ່ນ Admin ແທ້ບໍ່
    role = request.cookies.get("user_role")
    if role != "admin":
        return RedirectResponse(url="/sell")
    
    users = db.exec(select(User)).all()
    return templates.TemplateResponse("users.html", {"request": request, "users": users})

import pandas as pd # ສໍາລັບຈັດການຂໍ້ມູນ Excel

# --- 1. ໜ້າສະແດງປະຫວັດການຂາຍ (HTML) ---
@app.get("/sales-history", response_class=HTMLResponse)
def sales_history(request: Request, db: Session = Depends(get_db)):
    if request.cookies.get("user_role") != "admin":
        return RedirectResponse(url="/sell")
    
    # ດຶງຂໍ້ມູນການຂາຍທັງໝົດລຽງຈາກໃໝ່ຫາເກົ່າ
    sales = db.exec(select(SaleRecord).order_by(desc(SaleRecord.timestamp))).all()
    return templates.TemplateResponse("sales_history.html", {"request": request, "sales": sales})

# --- 2. ຟັງຊັນ Export ຂໍ້ມູນເປັນ Excel ---
@app.get("/export/sales") # ໃຫ້ຕົງກັບ Link ໃນປຸ່ມ Dashboard
def export_sales(db: Session = Depends(get_db)):
    sales = db.exec(select(SaleRecord)).all()
    
    if not sales:
        raise HTTPException(status_code=404, detail="ບໍ່ມີຂໍ້ມູນການຂາຍ")

    # ສ້າງລາຍຊື່ຂໍ້ມູນ
    data = [
        {"ວັນທີ": s.timestamp.strftime("%Y-%m-%d %H:%M"), 
         "ຊື່ສິນຄ້າ": s.product_name, 
         "ຈຳນວນ": s.quantity, 
         "ລວມເງິນ": s.total_price, 
         "ກຳໄລ": s.profit} 
        for s in sales
    ]
    
    df = pd.DataFrame(data)
    output = io.BytesIO()
    
    # ຂຽນລົງ Excel
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Sales_Report')
    
    output.seek(0)
    
    return StreamingResponse(
        output, 
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=minimart_sales.xlsx"}
    )

@app.get("/", response_class=HTMLResponse)
def read_dashboard(request: Request, db: Session = Depends(get_db)):
    # ... ຂໍ້ມູນອື່ນໆ ...
    recent_sales = db.exec(select(SaleRecord).order_by(desc(SaleRecord.timestamp)).limit(5)).all()
    return templates.TemplateResponse("index.html", {
        "request": request,
        "username": request.cookies.get("user_name"),
        "recent_sales": recent_sales, # ຕ້ອງມີໂຕນີ້ເພື່ອໄປວາດກາຟ
        "revenue": revenue,
        "profit": profit,
        "sales_count": len(sales_all)
    })
# --- 1. Route ສຳລັບເປີດໜ້າຟອມແກ້ໄຂ (GET) ---
@app.get("/edit-product/{product_id}", response_class=HTMLResponse)
def edit_product_page(request: Request, product_id: int, db: Session = Depends(get_db)):
    # ກວດສິດ Admin
    if request.cookies.get("user_role") != "admin":
        return RedirectResponse(url="/sell")
        
    product = db.get(Product, product_id)
    if not product:
        return HTMLResponse(content="<h1>ບໍ່ພົບສິນຄ້ານີ້</h1>", status_code=404)
        
    return templates.TemplateResponse("edit_product.html", {"request": request, "product": product})

# --- 2. Route ສຳລັບບັນທຶກການແກ້ໄຂ (POST) ---
@app.post("/edit-product/{product_id}")
async def update_product(
    product_id: int,
    name: str = Form(...),
    cost_price: float = Form(...),
    sale_price: float = Form(...),
    stock: int = Form(...),
    image: UploadFile = File(None),
    db: Session = Depends(get_db)
):
    product = db.get(Product, product_id)
    if not product:
        return {"error": "Product not found"}

    # ອັບເດດຂໍ້ມູນ
    product.name = name
    product.cost_price = cost_price
    product.sale_price = sale_price
    product.stock = stock

    # ຖ້າມີການອັບໂຫຼດຮູບໃໝ່
    if image and image.filename:
        filename = f"{datetime.now().timestamp()}_{image.filename}"
        with open(os.path.join(UPLOAD_DIR, filename), "wb") as buffer:
            shutil.copyfileobj(image.file, buffer)
        product.image_path = filename

    db.add(product)
    db.commit()
    return RedirectResponse(url="/products", status_code=303)

 # 1. ໂຕ @app ຕ້ອງຕິດຂອບຊ້າຍສຸດ (ບໍ່ມີຍໍ້ໜ້າ)
@app.post("/delete-product/{product_id}")
def delete_product(product_id: int, db: Session = Depends(get_db)):
    # 2. ເນື້ອໃນຂ້າງໃນຟັງຊັນ ຕ້ອງຍໍ້ໜ້າເຂົ້າໄປ 1 Tab ຫຼື 4 Spaces ໃຫ້ເທົ່າກັນທຸກແຖວ
    product = db.get(Product, product_id)
    if not product:
        return RedirectResponse(url="/products", status_code=303)

    # ລຶບຮູບພາບ...
    if product.image_path and product.image_path != "default.png":
        image_full_path = os.path.join("static/products", product.image_path)
        if os.path.exists(image_full_path):
            os.remove(image_full_path)

    db.delete(product)
    db.commit()
    return RedirectResponse(url="/products", status_code=303)



@app.get("/reports", response_class=HTMLResponse)
def show_reports(request: Request, db: Session = Depends(get_db)):
    # --- ສ່ວນທີ 1: ຍອດຂາຍມື້ນີ້ ແລະ ເດືອນນີ້ ---
    today = datetime.now().date()
    sales_today = db.exec(select(SaleRecord).where(func.date(SaleRecord.timestamp) == today)).all()
    total_today = sum(s.total_price for s in sales_today)
    
    this_month = today.month
    sales_month = db.exec(select(SaleRecord).where(func.extract('month', SaleRecord.timestamp) == this_month)).all()
    total_month = sum(s.total_price for s in sales_month)

    # --- ສ່ວນທີ 2: ຂໍ້ມູນກຣາຟ 7 ວັນຍ້ອນຫຼັງ ---
    labels_7days = []
    data_7days = []
    for i in range(6, -1, -1):
        d = (datetime.now() - timedelta(days=i)).date()
        labels_7days.append(d.strftime("%d/%m"))
        day_total = db.exec(select(func.sum(SaleRecord.total_price)).where(func.date(SaleRecord.timestamp) == d)).one()
        data_7days.append(day_total if day_total else 0)

    # --- ສ່ວນທີ 3: 5 ອັນດັບສິນຄ້າຂາຍດີ (Top 5 Best Sellers) ---
    # ⚠️ ໝາຍເຫດ: ໃຫ້ແນ່ໃຈວ່າແຖວເຫຼົ່ານີ້ຢູ່ພາຍໃຕ້ Function show_reports ແລະ ຍໍ້ໜ້າເທົ່າກັນ
    top_products_query = db.exec(
        select(Product.name, func.sum(SaleRecord.quantity).label("total_qty"))
        .join(SaleRecord, Product.id == SaleRecord.product_id)
        .group_by(Product.name)
        .order_by(desc("total_qty"))
        .limit(5)
    ).all()
    
    # ⚠️ ສອງແຖວລຸ່ມນີ້ຕ້ອງຊື່ກັບ top_products_query ເປະໆ (4 Spaces ຫຼື 1 Tab)
    top_labels = [p[0] for p in top_products_query]
    top_data = [p[1] for p in top_products_query]

    # ສົ່ງຂໍ້ມູນທັງໝົດໄປຫາ Template reports.html
    return templates.TemplateResponse("reports.html", {
        "request": request,
        "total_today": total_today,
        "total_month": total_month,
        "labels_7days": labels_7days,
        "data_7days": data_7days,
        "top_labels": top_labels,
        "top_data": top_data
    })