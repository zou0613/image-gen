#!/usr/bin/env python3
"""查询 Extroco 当前密钥可见的模型；不调用生图接口。"""
import argparse
import http.client
import json
import os
import sys


# 白名单用于安装验收，不代表账号可见的全部模型，也不作为自动回退顺序。
DEFAULT_MODEL = 'gpt-image-2.6-sunburst'
SEEDREAM = 'doubao-seedream-5-5-261028'
SUPPORTED = (DEFAULT_MODEL, 'gpt-image-2.6-flare', SEEDREAM)


def list_models(key):
    # 先验证本地变量，缺失或含不适合请求头的字符时不发请求。
    if not key:
        raise RuntimeError('缺少 EXTROCO_API_KEY。')
    if not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise RuntimeError('密钥格式不正确，请核对复制的值。')
    conn = http.client.HTTPSConnection('api.extroco.com', timeout=20)
    try:
        # 只读模型目录，不提交图片生成任务；鉴权信息放在请求头，不放在 URL 中。
        conn.request('GET', '/v1/models', headers={'Authorization': 'Bearer ' + key})
        response = conn.getresponse()
        # 401 和 403 分别提示核对密钥、检查权限，不把服务异常误判为需要换钥。
        if response.status == 401:
            raise RuntimeError('鉴权失败（401），请核对密钥或申请新密钥。')
        if response.status == 403:
            raise RuntimeError('权限不足（403），请检查账号权限与密钥分组。')
        if response.status != 200:
            raise RuntimeError('模型查询失败（HTTP %d），保留密钥，稍后重查。' % response.status)
        # 多读一字节检查响应是否超过 4 MiB，再解析 data 数组。
        limit = 4 * 1024 * 1024
        body = response.read(limit + 1)
        if len(body) > limit:
            raise ValueError
        rows = json.loads(body)['data']
        if not isinstance(rows, list):
            raise ValueError
        ids = []
        for row in rows:
            name = row['id']
            # 只输出可打印的模型 ID；若服务端把密钥混入名称，则拒绝整份响应。
            if not isinstance(name, str) or not name or not name.isprintable() or key in name:
                raise ValueError
            ids.append(name)
        return sorted(set(ids))
    except (OSError, http.client.HTTPException):
        raise RuntimeError('网络或服务异常，保留密钥，稍后重查。') from None
    except (ValueError, TypeError, KeyError, RecursionError):
        raise RuntimeError('无法解析服务返回的模型列表，保留密钥。') from None
    finally:
        conn.close()


def image_models(key):
    # 安装验收取已支持模型与可见模型的交集。可见不保证余额充足或支持某个参数。
    models = list_models(key)
    if not models:
        raise RuntimeError('模型列表为空，请检查账号权限。')
    found = [m for m in SUPPORTED if m in models]
    if not found:
        raise RuntimeError('密钥有效，但未查到已支持的生图模型。请检查「生图专用」分组。')
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    # 三种用法：默认列出全部；--model 精确查一个；--check-image 只列项目支持的生图模型。
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check-image', action='store_true', help='安装验收：仅列出匹配的已支持生图模型；未匹配时返回非零')
    mode.add_argument('--model', help='检查指定模型 ID 是否出现在列表里（精确匹配）')
    args = parser.parse_args()
    key = os.environ.get('EXTROCO_API_KEY', '')
    try:
        models = image_models(key) if args.check_image else list_models(key)
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (OSError, http.client.HTTPException):
        sys.exit('模型查询未完成，请检查网络连接。')
    except (ValueError, TypeError, KeyError, RecursionError):
        sys.exit('无法解析服务返回的模型列表。')
    if args.model is not None:
        if args.model not in models:
            sys.exit('未在当前账号的模型列表中找到该 ID。')
        print('当前账号可见该模型。')
    else:
        print('\n'.join(models) if models else '当前账号的模型列表为空。')


if __name__ == '__main__':
    main()
