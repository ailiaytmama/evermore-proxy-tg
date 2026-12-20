"""Read-only check for Selfwork acquiring orders. Never change subscriptions."""
import base64
import getpass
import http.client
import json
import os
import sys
from urllib.parse import urlencode

def check(site, secret, order, kopecks):
    if not site or ':' in site or not secret or not order or type(kopecks) is not int or kopecks <= 0:
        raise ValueError('invalid input')
    auth = base64.b64encode(f'{site}:{secret}'.encode()).decode()
    conn = http.client.HTTPSConnection('pro.selfwork.ru', timeout=10)
    try:
        path = '/merchant/v1/status?' + urlencode({'order_id': order})
        conn.request('GET', path, headers={'Authorization': 'Basic ' + auth})
        response = conn.getresponse()
        if response.status != 200:
            return {401: 'unauthorized', 403: 'forbidden', 404: 'missing'}.get(response.status, 'unknown')
        data = json.loads(response.read(65536))
    finally:
        conn.close()
    if not isinstance(data, dict) or data.get('order_id') != order or data.get('currency') != 'RUB' or type(data.get('amount')) is not int or data['amount'] != kopecks:
        return 'mismatch'
    status = data.get('status')
    return status if status in ('succeeded','pending','failed','canceled') else 'unknown'

if __name__ == '__main__':
    try:
        site = os.getenv('EVERMORE_SELFWORK_SITE_ID') or input('ID сайта: ').strip()
        order = input('Номер заказа Selfwork: ').strip()
        amount = int(input('Ожидаемая сумма в копейках (180 ₽ = 18000): '))
        key = os.getenv('EVERMORE_SELFWORK_SECRET') or getpass.getpass('Секретный ключ: ')
        result = check(site, key, order, amount)
    except (ValueError, EOFError, OSError, http.client.HTTPException):
        result = 'unknown'
    print({'succeeded':'Оплата подтверждена', 'pending':'Ожидает оплаты',
           'failed':'Ошибка платежа', 'canceled':'Отменён', 'unauthorized':'Проверьте ID сайта и ключ',
           'forbidden':'Нет доступа', 'missing':'Заказ не найден', 'mismatch':'Данные заказа не совпали',
           'unknown':'Не удалось проверить платёж'}[result])
    sys.exit(0 if result == 'succeeded' else 1)
