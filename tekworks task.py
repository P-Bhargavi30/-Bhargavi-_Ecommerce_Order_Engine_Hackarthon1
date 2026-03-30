import threading
import time
import random
from uuid import uuid4
from datetime import datetime
from collections import deque

# -------------------- GLOBAL STORAGE --------------------
products = {}
carts = {}
orders = {}
logs = []
reservations = {}
idempotency_keys = set()
user_order_times = {}

event_queue = deque()

lock = threading.Lock()
FAILURE_MODE = False

LOW_STOCK = 2
RESERVE_TIME = 15
HIGH_VALUE = 100000


# -------------------- LOGGER --------------------
def log(msg):
    entry = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    logs.append(entry)
    print(entry)


# -------------------- FAILURE INJECTION --------------------
def maybe_fail(stage):
    if FAILURE_MODE and random.choice([True, False]):
        raise Exception(f"Failure at {stage}")


# -------------------- PRODUCT SERVICE --------------------
class ProductService:
    def add_product(self):
        pid = input("Product ID: ")
        if pid in products:
            print("Duplicate ID")
            return
        name = input("Name: ")
        price = int(input("Price: "))
        stock = int(input("Stock: "))
        products[pid] = {"name": name, "price": price, "stock": stock}
        log(f"Product {pid} added")

    def view_products(self):
        for pid, p in products.items():
            print(pid, p)

    def low_stock(self):
        for pid, p in products.items():
            if p["stock"] <= LOW_STOCK:
                print("Low stock:", pid, p)


# -------------------- CART SERVICE --------------------
class CartService:
    def add(self):
        user = input("User: ")
        pid = input("Product ID: ")
        qty = int(input("Qty: "))

        with lock:
            if pid not in products or products[pid]["stock"] < qty:
                print("Stock not available")
                return

            products[pid]["stock"] -= qty
            carts.setdefault(user, {})
            carts[user][pid] = carts[user].get(pid, 0) + qty

            reservations[(user, pid)] = (qty, time.time() + RESERVE_TIME)
            log(f"{user} added {pid} qty={qty}")

    def remove(self):
        user = input("User: ")
        pid = input("Product ID: ")

        with lock:
            if user in carts and pid in carts[user]:
                qty = carts[user][pid]
                products[pid]["stock"] += qty
                del carts[user][pid]
                log(f"{user} removed {pid}")

    def view(self):
        user = input("User: ")
        print(carts.get(user, {}))


# -------------------- DISCOUNT --------------------
def apply_discount(cart, coupon):
    total = 0
    discount = 0

    for pid, qty in cart.items():
        sub = products[pid]["price"] * qty
        total += sub
        if qty > 3:
            discount += sub * 0.05

    if coupon == "SAVE10":
        discount += total * 0.10
    elif coupon == "FLAT200":
        discount += 200
    elif total > 1000:
        discount += total * 0.10

    return max(0, total - discount)


# -------------------- FRAUD --------------------
def fraud_check(user, amount):
    now = time.time()
    user_order_times.setdefault(user, [])
    user_order_times[user] = [t for t in user_order_times[user] if now - t < 60]
    user_order_times[user].append(now)

    if len(user_order_times[user]) >= 3:
        print("Fraud Alert: Too many orders")

    if amount > HIGH_VALUE:
        print("Fraud Alert: High value order")


# -------------------- EVENT SYSTEM --------------------
def push_event(e):
    event_queue.append(e)

def process_events():
    while event_queue:
        e = event_queue.popleft()
        print("Event:", e)
        if random.choice([False, False, True]):
            print("Event failed → stopping")
            break


# -------------------- ORDER SERVICE --------------------
class OrderService:
    def place(self):
        user = input("User: ")
        key = input("Idempotency Key: ")
        coupon = input("Coupon: ")

        with lock:
            if key in idempotency_keys:
                print("Duplicate request blocked")
                return

            idempotency_keys.add(key)

            cart = carts.get(user, {})
            if not cart:
                print("Cart empty")
                return

            order_id = str(uuid4())
            reserved = []

            try:
                total = apply_discount(cart, coupon)
                fraud_check(user, total)

                # Reserve check
                for pid, qty in cart.items():
                    maybe_fail("Inventory")
                    reserved.append((pid, qty))

                maybe_fail("Order Creation")

                # Payment
                for _ in range(3):
                    if random.choice([True, False]):
                        break
                else:
                    raise Exception("Payment failed")

                orders[order_id] = {
                    "user": user,
                    "items": cart.copy(),
                    "total": total,
                    "status": "COMPLETED"
                }

                carts[user] = {}

                push_event("ORDER_CREATED")
                push_event("PAYMENT_SUCCESS")
                push_event("INVENTORY_UPDATED")

                process_events()

                log(f"Order {order_id} created")

            except Exception as e:
                print(e)
                print("Rollback...")

                for pid, qty in reserved:
                    products[pid]["stock"] += qty

    def cancel(self):
        oid = input("Order ID: ")

        with lock:
            if oid not in orders:
                print("Not found")
                return

            if orders[oid]["status"] == "CANCELLED":
                print("Already cancelled")
                return

            for pid, qty in orders[oid]["items"].items():
                products[pid]["stock"] += qty

            orders[oid]["status"] = "CANCELLED"
            log(f"{oid} cancelled")

    def view(self):
        for oid, o in orders.items():
            print(oid, o)

    def return_product(self):
        oid = input("Order ID: ")

        if oid not in orders:
            print("Not found")
            return

        order = orders[oid]

        for pid, qty in order["items"].items():
            ret = int(input(f"{pid} return qty: "))
            if ret <= qty:
                products[pid]["stock"] += ret
                order["items"][pid] -= ret
                order["total"] -= products[pid]["price"] * ret

        log(f"Return processed {oid}")


# -------------------- RESERVATION EXPIRY --------------------
def monitor_reservations():
    while True:
        time.sleep(3)
        with lock:
            now = time.time()
            expired = []

            for k, (qty, exp) in reservations.items():
                if now > exp:
                    user, pid = k
                    products[pid]["stock"] += qty
                    expired.append(k)
                    log(f"{user} reservation expired")

            for k in expired:
                del reservations[k]


# -------------------- CONCURRENCY --------------------
def simulate_users():
    def task():
        try:
            CartService().add()
        except:
            pass

    t1 = threading.Thread(target=task)
    t2 = threading.Thread(target=task)

    t1.start()
    t2.start()
    t1.join()
    t2.join()


# -------------------- MENU --------------------
def menu():
    global FAILURE_MODE

    threading.Thread(target=monitor_reservations, daemon=True).start()

    ps = ProductService()
    cs = CartService()
    os = OrderService()

    while True:
        print("\n===== FINAL MENU =====")
        print("1.Add Product")
        print("2.View Products")
        print("3.Add to Cart")
        print("4.Remove from Cart")
        print("5.View Cart")
        print("6.Apply Coupon (during order)")
        print("7.Place Order")
        print("8.Cancel Order")
        print("9.View Orders")
        print("10.Low Stock Alert")
        print("11.Return Product")
        print("12.Simulate Concurrent Users")
        print("13.View Logs")
        print("14.Trigger Failure Mode")
        print("0.Exit")

        ch = input("Choice: ")

        if ch == "1":
            ps.add_product()
        elif ch == "2":
            ps.view_products()
        elif ch == "3":
            cs.add()
        elif ch == "4":
            cs.remove()
        elif ch == "5":
            cs.view()
        elif ch == "7":
            os.place()
        elif ch == "8":
            os.cancel()
        elif ch == "9":
            os.view()
        elif ch == "10":
            ps.low_stock()
        elif ch == "11":
            os.return_product()
        elif ch == "12":
            simulate_users()
        elif ch == "13":
            for l in logs:
                print(l)
        elif ch == "14":
            FAILURE_MODE = not FAILURE_MODE
            print("Failure Mode:", FAILURE_MODE)
        elif ch == "0":
            break
        else:
            print("Invalid choice")


# -------------------- RUN --------------------
menu()
