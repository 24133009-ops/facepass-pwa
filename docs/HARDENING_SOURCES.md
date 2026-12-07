# Nguồn chính thống đã kiểm tra

Ngày kiểm tra 07/12/2026; ghi phiên bản đã quan sát, không tự suy rằng luôn là mới nhất sau ngày này.

- [actions/checkout release API](https://api.github.com/repos/actions/checkout/releases/latest): v7.0.1, commit `3d3c42e5aac5ba805825da76410c181273ba90b1` từ endpoint `/commits/v7.0.1`.
- [actions/setup-node release API](https://api.github.com/repos/actions/setup-node/releases/latest): v7.2.0, commit `8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce`.
- [actions/setup-python releases](https://github.com/actions/setup-python/releases): v7.1.0, commit `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0`.
- [Gitleaks official release API](https://api.github.com/repos/gitleaks/gitleaks/releases/latest): v8.30.1; CI kiểm SHA256 archive Linux; local Windows archive cũng kiểm SHA256 theo asset digest API.
- [Node official distribution index](https://nodejs.org/dist/index.json): CI chọn `lts/*`. Local dùng Node 24.17.0 sẵn có; không thay Node hệ thống.
- [Pillow 13.0.0 release notes](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html), [metadata PyPI](https://pypi.org/pypi/Pillow/13.0.0/json): hỗ trợ Python 3.12. `pip-audit` đã phát hiện Pillow 12.3.0 có advisory và chỉ ra 13.0.0; nâng cả function/layer rồi kiểm thử lại, không ignore advisory.
- Frontend metadata đọc bằng `npm view` trên registry chính thức; Vitest 5 yêu cầu Vite >=6.4.0, chọn Vite 7.3.8/plugin React 5.2.0 tương thích. `npm audit fix` sửa cross-spawn critical bằng bản vá tương thích. Các advisory moderate Workbox/glob còn phải ghi rõ; không dùng `--force` hoặc che audit.
