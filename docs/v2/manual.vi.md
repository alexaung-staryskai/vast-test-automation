# VAST Test Bench 2: Hướng dẫn cho người kiểm thử

Phiên bản 2.1.18 ("Sites and plans"). Soạn ngày 2026-12-17, cập nhật ngày 2026-12-21 cho các thay đổi đến 2.1.18.

Tài liệu này đi theo ứng dụng từ đầu đến cuối: mở một site, chuẩn bị, tạo kế hoạch kiểm thử, chạy, đọc kết quả và
bàn giao báo cáo. Mỗi bước nêu rõ **việc bước đó làm**, **việc bạn làm** và **thế nào là đạt**.

Tên màn hình và tên nút được viết **in đậm**, đúng như ứng dụng hiển thị trong giao diện tiếng Việt. Lần đầu xuất
hiện, tên tiếng Anh được ghi trong ngoặc để người dùng giao diện tiếng Anh cũng theo được. Đường dẫn (route) của mỗi
màn hình được ghi dạng `code`, ví dụ `#/site/plans`. Bạn có thể gõ route sau địa chỉ của ứng dụng để đi thẳng tới đó.

> **Thuật ngữ dùng thống nhất trong tài liệu này:** site (một cluster của khách hàng), kế hoạch kiểm thử (test plan),
> mục tiêu (goal), máy (machine, tức máy khách kiểm thử), vòng (round), số liệu ổn định (steady figure), độ dao động
> (spread), nhóm địa chỉ (address pool, tức VIP pool), vùng kiểm thử (test area). Tên công cụ, giao thức và tùy chọn
> được giữ nguyên tiếng Anh: elbencho, fio, vperfcheck, NFSv3, NFSv4, S3, nconnect, remoteports, spread_reads,
> spread_writes, VMS, VIP, CNode, DBox, QoS. Xem [11. Thuật ngữ](#11-glossary).

## Mục lục

0. [Về tài liệu này](#0-about-this-manual)
1. [Trước khi bắt đầu](#1-before-you-start)
2. [Khởi động ứng dụng và mở một site](#2-start-the-app-and-open-a-site)
3. [Chuẩn bị, từng bước](#3-get-ready-step-by-step)
4. [Kế hoạch kiểm thử](#4-test-plans)
5. [Chạy một kế hoạch](#5-run-a-plan)
6. [Đọc kết quả](#6-read-the-results)
7. [Báo cáo và trình bày](#7-report-and-present)
8. [Dọn dẹp và bàn giao](#8-clean-up-and-hand-over)
9. [Phương pháp: vì sao các con số đáng tin cậy](#9-method-why-the-numbers-can-be-trusted)
10. [Xử lý sự cố](#10-troubleshooting)
11. [Thuật ngữ](#11-glossary)
12. [Phiếu ghi chép](#12-record-sheet)
13. [Giới hạn đã biết của 2.1.18](#13-known-limits-of-2118)

---

<a id="0-about-this-manual"></a>

## 0. Về tài liệu này

**Dành cho ai.** Người kiểm thử lần đầu chạy bài kiểm thử hiệu năng VAST (một POC) cho khách hàng. Bạn không cần biết
elbencho hay fio. Bạn cần biết cách đăng nhập vào một máy Linux bằng SSH.

**Ứng dụng làm gì.** VAST Test Bench chạy trên laptop của bạn. Ứng dụng kết nối tới cluster VAST của khách hàng (VMS)
và tới các máy kiểm thử. Ứng dụng thiết lập một vùng kiểm thử trên cluster, chuẩn bị các máy, chạy các bài kiểm thử
hiệu năng chuẩn và tạo báo cáo. Các bài kiểm thử giống nhau ở mọi site, nên kết quả có thể so sánh và lặp lại.

**Quy trình gồm bốn giai đoạn:**

| Giai đoạn | Việc diễn ra | Màn hình |
|---|---|---|
| 1. Chuẩn bị | Kết nối tới cluster, tạo vùng kiểm thử, thêm máy, kiểm tra mạng và mount | **Kết nối cluster** (Cluster connection), **Vùng kiểm thử** (Test area), **Máy** (Machines), **Mạng và mount** (Network and mounts) |
| 2. Lập kế hoạch | Tạo kế hoạch kiểm thử với các mục tiêu lấy từ sizer của khách hàng, và áp dụng cài đặt đề xuất | **Kế hoạch kiểm thử** (Test plans), **Cài đặt đề xuất** (Suggested settings) |
| 3. Chạy | Ứng dụng kiểm tra môi trường, chạy vperfcheck nếu bạn muốn, rồi chạy các mục tiêu | **Kiểm tra môi trường** (Environment check), **Kiểm tra sức khỏe VAST** (VAST health check), **Chạy trực tiếp** (Live run) |
| 4. Kết quả | Đọc số liệu ổn định, tạo báo cáo, trình bày, dọn dẹp | **Kết quả** (Results), **Báo cáo** (Reports), **Dọn dẹp** (Clean up) |

**Những gì thay đổi so với phiên bản 1.x.**

- Phiên bản 1 dùng các tab (①, ②, Workbench). Phiên bản 2 dùng **site** và **kế hoạch kiểm thử**. Mỗi site là một
  cluster của khách hàng. Một site chứa các kế hoạch kiểm thử. Một kế hoạch kiểm thử chứa các mục tiêu.
- Ứng dụng tự tinh chỉnh từng mục tiêu và báo cáo **số liệu ổn định**, không phải một vòng may mắn.
- Mỗi đề xuất đều có lý do (**Lý do** / Why) và nguồn (**Nguồn** / Sources).
- Console và cài đặt thô vẫn còn. Hãy bật **Chế độ nâng cao** (Advanced mode) ở cuối menu bên.
- Các màn hình của phiên bản 1 vẫn có tại `/classic`, đầy đủ tính năng. Chỉ dùng khi không có kế hoạch kiểm thử nào
  đang chạy.

**Những gì thay đổi trong 2.1.**

- **Máy**, **Mạng và mount** và thẻ nhóm địa chỉ dễ dùng hơn (xem 3.2 đến 3.4).
- **Kiểm tra cho site này** (Checks for this site) chạy kiểm tra môi trường và kiểm tra đường mạng mà không cần kế
  hoạch kiểm thử (xem 3.4).
- Các bước kiểm tra hiển thị thanh tiến độ với từng bước và từng máy.
- Màn hình kế hoạch có nút **Chạy kế hoạch** (Run plan) cạnh nút **Lưu** (Save), kèm một dòng cho biết vì sao kế hoạch
  chưa chạy được (xem 4.2).
- Bài kiểm thử, lần kiểm tra và console vẫn chạy tiếp khi bạn tải lại trang hoặc mở màn hình khác. Menu bên hiển thị
  những gì đang chạy, kèm liên kết để quay lại (xem 5.3).
- Các lệnh (elbencho, fio, vperfcheck, iperf3, mount) hiển thị trên một thẻ, mỗi dòng một nhóm tùy chọn (xem 5.3).
- **Nhật ký** (Logs) có hai khung: danh sách nhật ký bên trái, nhật ký bạn chọn bên phải (xem 10).
- Mục tiêu fio chạy 3 vòng và báo số liệu ổn định kèm độ dao động (xem 5.4).
- Bài kiểm thử S3 chọn kích thước phần tải lên (upload part size) mà S3 chấp nhận cho kích thước của đối tượng kiểm
  thử (xem 5.1).

---

<a id="1-before-you-start"></a>

## 1. Trước khi bắt đầu

Dành khoảng 1 đến 2 giờ cho site đầu tiên. Chuẩn bị sẵn:

| Bạn cần | Vì sao | Lấy ở đâu |
|---|---|---|
| VPN của khách hàng, đã kết nối | Ứng dụng giao tiếp với VMS và các máy qua VPN | Khách hàng |
| Địa chỉ VMS (bắt đầu bằng `https://`) | Ứng dụng đăng nhập vào cluster | Khách hàng hoặc VAST SE |
| Một API token của VMS, hoặc tên người dùng và mật khẩu | Ứng dụng tạo vùng kiểm thử | VMS → API tokens, hoặc quản trị viên cluster |
| Các máy khách: địa chỉ, người dùng, mật khẩu hoặc khóa | Ứng dụng đăng nhập bằng SSH để chạy kiểm thử | Khách hàng |
| Quyền `sudo` trên mọi máy | Cần để mount và cài phần mềm | Khách hàng |
| Mức đích từ sizer: GB/s và IOPS | Mỗi mục tiêu cần một mức đích | VAST sizer của thương vụ này |
| Số lượng DBox và CNode | Để tính kích thước bộ dữ liệu và kỳ vọng | Sizer, hoặc VMS |
| Python 3.10 trở lên trên laptop | Ứng dụng chạy bằng Python | python.org |

**Nên biết:**

- Dùng cùng các máy cho mọi lần chạy của một site. Không thể so sánh kết quả từ các máy khác nhau.
- Nhiều máy hơn tạo được nhiều tải hơn. Theo quy tắc chung, dùng ít nhất một máy cho mỗi CNode, hoặc cài driver
  VAST NFS.
- Các máy kiểm thử không nên chạy thứ gì khác trong khi kiểm thử.

---

<a id="2-start-the-app-and-open-a-site"></a>

## 2. Khởi động ứng dụng và mở một site

### 2.1 Khởi động và dừng

| Hệ điều hành | Khởi động | Dừng |
|---|---|---|
| Windows | Nhấp đúp `run.bat` | Nhấp đúp `stop.bat`, hoặc Ctrl+C trong cửa sổ đang chạy |
| macOS | Nhấp đúp `run.command` | Nhấp đúp `stop.command`, hoặc Ctrl+C |
| Linux | `./run.sh` | `./stop.sh`, hoặc Ctrl+C |

Lần khởi động đầu tiên mất 1 đến 2 phút để cài những gì ứng dụng cần. Các lần sau chỉ mất vài giây.

Ứng dụng mở trong trình duyệt tại **http://127.0.0.1:8080**. Ứng dụng chỉ lắng nghe trên laptop của bạn. Không ai
khác truy cập được.

Số phiên bản nằm ở đầu menu bên trái (ví dụ **2.1.18**). Hãy cho biết số này khi bạn báo lỗi.

### 2.2 Màn hình Tất cả site (`#/`)

**Việc nó làm.** Liệt kê các site của bạn. Mỗi site là một cluster của khách hàng. Mọi thứ liên quan được lưu trong
một thư mục trên laptop: cài đặt, hồ sơ vùng kiểm thử, máy, kế hoạch kiểm thử, kết quả, báo cáo và nhật ký.

**Việc bạn làm.**

- Để tạo site mới, bấm **+ Site mới** (+ New site).
- Để mở site mà đồng nghiệp gửi, bấm **Nhập site** (Import site) và chọn tệp `.zip`. Nhập không bao giờ ghi đè site
  có sẵn.
- Để mở site bạn đã có, bấm **Đến site** (Go to site) trên thẻ của site đó.
- Mới làm quen với kiểm thử hiệu năng? Hãy đọc hộp **Mới làm quen với kiểm thử hiệu năng?** (New to performance
  testing?) ở bên phải.

### 2.3 Tạo site (`#/new-site`)

1. **1 · Về site** (1 · About the site): nhập **Tên site** (Site name) (2 đến 64 ký tự: chữ cái, chữ số, dấu cách,
   dấu chấm, gạch ngang hoặc gạch dưới). Thêm **Mô tả** (Description), ví dụ tên khách hàng, địa điểm và tên bạn.
2. **2 · Bắt đầu từ** (2 · Start from): chọn một.
   - **Thiết lập chuẩn** (Standard setup): giá trị mặc định an toàn. Dùng khi bạn không chắc chắn.
   - **Mẫu** (Template): một cấu hình có sẵn từ thư mục mẫu.
   - **Sao chép site khác** (Copy another site): dùng lại cluster, máy và cài đặt của một site khác. Vùng kiểm thử và
     kết quả của site đó không được sao chép.
3. Bấm **Tạo site và chuẩn bị** (Create site and get it ready).

**Thế nào là đạt.** Màn hình **Tổng quan** (Overview) của site mới mở ra, hiển thị **Chuẩn bị: xong 0 / 4**
(Get ready: 0 of 4 done).

### 2.4 Xuất và nhập site

- **Xuất** (Export): trên thẻ site, hoặc **Tổng quan › Xuất site** (Overview › Export site). Chọn **Chỉ cài đặt**
  (Settings only) hoặc **Mọi thứ, kèm kết quả và nhật ký** (Everything, with results and logs). Để tắt **Kèm cả mật
  khẩu và khóa S3 đã lưu** (Also include saved passwords and S3 keys), trừ khi bạn gửi tệp cho chính mình.
- **Nhập** (Import): **Tất cả site › Nhập site**. Nếu tên đã có, site được đổi tên. Mật khẩu đã lưu không được nhập
  trừ khi chúng có trong tệp `.zip`. Hãy nhập lại mật khẩu máy ở màn hình **Máy**.

Hãy xuất site kèm kết quả trước khi dọn dẹp (xem [mục 8](#8-clean-up-and-hand-over)).

---

<a id="3-get-ready-step-by-step"></a>

## 3. Chuẩn bị, từng bước

Menu bên hiển thị bốn bước dưới mục **Chuẩn bị** (Get ready). Mỗi màn hình kết thúc bằng một nút **Tiếp:** (Next:)
dẫn sang bước sau. Màn hình **Tổng quan** cho biết đã xong bao nhiêu bước và đề xuất bước tiếp theo.

### 3.1 Kết nối tới VMS (`#/site/cluster`)

**Việc nó làm.** Lưu cách ứng dụng đăng nhập vào cluster và kiểm tra việc đó. Việc kiểm tra không thay đổi gì trên
cluster.

**Việc bạn làm.**

1. **Địa chỉ quản lý** (Management address): địa chỉ VMS, bắt đầu bằng `https://`.
2. **Đăng nhập bằng** (Sign in with): **API token** (khuyên dùng), hoặc **Tên người dùng** (User name) và **Mật
   khẩu** (Password). Bạn có thể nhập `${env:VMS_API_TOKEN}` để đọc token từ biến môi trường, để token không bị lưu
   vào tệp.
3. Chỉ mở **Nâng cao: đường dẫn API, thời gian chờ, chứng chỉ** (Advanced: API path, timeout, certificate) khi cần:
   - **Đường dẫn API** (API path): VMS 5.5 dùng `/api/v8`.
   - **Kiểm tra chứng chỉ** (Check the certificate): tắt đi nếu dùng chứng chỉ tự ký.
4. Bấm **Kiểm tra kết nối** (Test connection), rồi **Lưu và đến vùng kiểm thử** (Save and go to test area).

**Thế nào là đạt.** Trạng thái hiển thị **Đã kết nối** (Connected), kèm tên cluster, phiên bản phần mềm và trạng
thái.

**Nếu thất bại:**

| Thông báo | Việc cần làm |
|---|---|
| Token đã hết hạn hoặc không đúng | Nhờ quản trị viên cluster cấp API token mới |
| Không kết nối được (Could not connect) | Kiểm tra địa chỉ và VPN đã bật chưa |
| Lỗi chứng chỉ | Tắt **Kiểm tra chứng chỉ** |

### 3.2 Vùng kiểm thử: tenant, địa chỉ, giới hạn dung lượng và tốc độ (`#/site/test-area`)

**Việc nó làm.** Tạo một không gian tách biệt trên cluster chỉ dành cho kiểm thử: tenant riêng, thông tin đăng nhập,
một nhóm địa chỉ (VIP pool), giới hạn dung lượng, giới hạn tốc độ, quy tắc truy cập, một thư mục (view) và một
bucket. Không động đến bất cứ thứ gì khác trên cluster. Mỗi site có một vùng kiểm thử.

**Việc bạn làm.**

1. Bấm **Kiểm tra tên còn trống** (Check names are free). Nếu một tên đã được dùng, hãy đổi tên vùng kiểm thử, hoặc
   bấm **Sửa tên** (Edit names).
2. Chọn địa chỉ trong **Chọn nhóm địa chỉ (VIP pool)** (Choose the address pool):
   - Nhập **Mạng (ba phần đầu của địa chỉ)** (Network (first three parts of the address)), ví dụ `192.0.2`.
   - Bấm **Hiện bản đồ địa chỉ** (Show the address map). Địa chỉ trống có màu xanh lá.
   - Bấm vào địa chỉ đầu tiên của dải, rồi địa chỉ cuối cùng. **Địa chỉ đầu** (Start address) và **Địa chỉ cuối**
     (End address) được điền tự động. Hoặc bấm **Chọn một khối trống** (Pick a free block) để ứng dụng tự chọn.
   - Bấm **Dùng dải này** (Use this range) bên dưới bản đồ.

   Dùng ít nhất 5 địa chỉ. Quy tắc chung: ít nhất mỗi máy một địa chỉ, cộng thêm một.

   **Mạng nằm ngoài các dải được phép.** Bản đồ vẫn mở, và mọi địa chỉ hiển thị **Không được phép** (Not allowed).
   Bấm **Cho phép mạng này** (Allow this network) để thêm mạng đó (.1 đến .254) vào
   **Cài đặt site › Vùng kiểm thử › Các dải mà pool có thể dùng**. Chỉ dùng khi các địa chỉ này còn trống để kiểm
   thử. Cài đặt cũ được giữ làm bản sao lưu.
3. Bấm **Thiết lập vùng kiểm thử** (Set up test area), rồi **Thiết lập** (Set up). Ứng dụng chạy từng bước theo thứ
   tự. Nếu một tên đã được dùng, bước đó sẽ dừng và báo cho bạn.
4. Trong **Giới hạn dung lượng và tốc độ** (Space and speed limits), bấm **Gỡ để kiểm thử** (Lift for testing) bên
   cạnh **Giới hạn tốc độ** (Speed limits).

   Hoặc, trước khi bấm **Thiết lập vùng kiểm thử** (Set up test area), đặt **Giới hạn tốc độ đọc** (Read speed limit) và **Giới hạn tốc độ ghi** (Write speed limit) bằng 0 trong **Sửa tên** (Edit names). Khi đó không có giới hạn tốc độ nào được tạo, nên không cần gỡ hay đặt lại.

**Vì sao phải gỡ giới hạn tốc độ.** Giới hạn tốc độ QoS (chất lượng dịch vụ) sẽ chặn mọi kết quả. Chính sách QoS
còn có thể cho phép "burst" (tăng vọt) ngắn vượt giới hạn. Khi đó bài kiểm thử ngắn sẽ đo phần burst, không phải tốc
độ ổn định. Hãy gỡ giới hạn khi kiểm thử. Ứng dụng lưu lại các giá trị. Bấm **Bật lại giới hạn** (Put limits back)
khi bạn xong.

**Thế nào là đạt.** **Đã xong cả N bước thiết lập** (All N setup steps are done). Phần chi tiết hiển thị tenant, địa
chỉ, thư mục, NFS export, ví dụ mount, địa chỉ S3 và bucket. **Giới hạn tốc độ** hiển thị **Tắt: không giới hạn tốc
độ trên thư mục** (Off: no speed limit on the folder).

- **Hiện thông tin đăng nhập** (Show logins) hiển thị mật khẩu quản trị và khóa S3 của vùng kiểm thử. Hãy giữ bí mật.
- **Ví dụ mount** (Mount examples) hiển thị một lệnh mount cho mỗi phiên bản NFS đang bật, qua TCP và qua RDMA, mỗi
  lệnh có nút **Sao chép** (Copy). Dùng các lệnh này để mount thủ công một máy.
- **Đăng nhập S3** (S3 sign-in) hiển thị địa chỉ S3, bucket và access key. Secret key được ẩn; **Hiện** (Show) hiển
  thị nó trong 30 giây.
- **Xuất hồ sơ thiết lập** (Export setup record) lưu hồ sơ những gì đã được tạo.
- Mục tiêu NFSv4 cần bật NFS4 cho thư mục: **Sửa tên › Giao thức** (Edit names › Protocols) trước khi thiết lập.

### 3.3 Máy (`#/site/machines`)

**Việc nó làm.** Quản lý danh sách máy kiểm thử. Kết nối tới các máy bằng SSH, kiểm tra phần mềm và cài những gì
còn thiếu.

**Việc bạn làm.**

1. Bấm **+ Thêm máy** (+ Add machine). Nhập tên, địa chỉ và cách đăng nhập trong cửa sổ bật lên. Lặp lại cho từng
   máy. Mỗi hàng có **Sửa** (Edit), **Kết nối** (Connect) hoặc **Ngắt kết nối** (Disconnect), và **Xóa** (Delete).
2. Bấm **Kết nối tất cả** (Connect all).
3. Xem thẻ **Gói còn thiếu** (Missing packages). Thẻ hiện **Chưa kiểm tra** (Not checked yet) cho đến khi có một lần
   kiểm tra chạy. Bấm **Kiểm tra tất cả** (Check all) để kết nối mọi máy chưa kết nối và kiểm tra mọi máy cùng lúc.
   Sau đó bấm **Cài đặt** (Install) cho một máy, hoặc **Cài đặt tất cả** (Install all): ứng dụng liệt kê gói nào sẽ
   cài trên máy nào và hỏi bạn trước khi cài. Mỗi máy hiện tiến độ của nó (đang chờ, đang chạy, xong hoặc thất bại).
   Thao tác này cài elbencho, fio, iperf3 và các công cụ khác. Ứng dụng không cài gì nếu bạn không yêu cầu.
4. Cột **Driver VAST NFS** (VAST NFS driver) cho biết driver đã được cài hay chưa. Driver mới chỉ được nạp sau khi
   máy khởi động lại. Hãy unmount VAST trước khi gỡ hoặc cài lại driver.
5. Bấm **Mở console** (Open consoles) (Chế độ nâng cao) nếu bạn muốn theo dõi các máy.

**Máy điều phối** (coordinator). Máy đầu tiên trong danh sách là máy điều phối. Trong lần chạy, nó gửi lệnh tới các
máy khác và cộng dồn kết quả. Nó cũng tạo tải.

**Một máy = một host.** Không thêm cùng một máy hai lần dưới hai tên. Hai mục cho cùng một host sẽ nhân đôi tải trên
một máy và làm sai kết quả. Kiểm tra môi trường sẽ cảnh báo khi có máy trùng.

**Thế nào là đạt.** **N máy · tất cả sẵn sàng** (N machines · all ready). Mỗi máy hiển thị cấu hình (số nhân, GB),
card mạng và **sẵn sàng** (ready).

Nếu một máy không kết nối được, bấm **Chi tiết › Thử đăng nhập từng bước** (Details › Test sign-in step by step) để
xem lý do.

### 3.4 Mạng và mount (`#/site/network`)

**Việc nó làm.** Kiểm tra đường đi từ mỗi máy tới cluster. Sau đó mount thư mục kiểm thử trên mọi máy. Hiển thị cài
đặt mount và đề xuất cài đặt tốt hơn.

**Việc bạn làm.**

1. Trong **Kiểm tra cho site này** (Checks for this site), bấm **Chạy tất cả kiểm tra** (Run all checks). Không cần
   kế hoạch kiểm thử. Các bước kiểm tra chỉ đọc; không thay đổi gì trên các máy hay cluster:
   - **Kiểm tra môi trường** (Environment check): card mạng, MTU, phần mềm của từng máy, và máy có tới được nhóm địa
     chỉ hay không.
   - **Đường mạng** (Network path): gói tin lớn nhất tới được cluster (path MTU, dùng tracepath) và tốc độ giữa các
     máy (iperf3, mỗi lần 5 giây).

   Thanh tiến độ hiển thị từng bước và từng máy trong khi kiểm tra chạy. Các đề xuất từ những bước kiểm tra này được
   lưu cho kế hoạch mới.
2. Xem **Cài đặt mount** (Mount settings) và **Đề xuất** (Suggestions). Bấm **Dùng** (Use this) trên một đề xuất, rồi
   **Lưu cài đặt mount** (Save mount settings). Chỉ các giao thức đang bật cho vùng kiểm thử mới được hiển thị.
3. Với mỗi phiên bản NFS, chọn **Truyền tải** (Transport): **TCP**, hoặc **RDMA** kèm cổng (mặc định 20049). RDMA là
   cách truyền tải, không phải giao thức. RDMA cần card RDMA và driver VAST NFS; các bước kiểm tra hiển thị **RDMA sẵn
   sàng** (RDMA ready) cho từng máy. Hãy lấy kết quả TCP trước, rồi so sánh.
4. Bấm **Mount** cho NFSv3 (và NFSv4 nếu bạn kiểm thử). Sau đó bấm **Kiểm tra** (Check).

Giải thích cài đặt mount bằng lời đơn giản:

| Cài đặt | Diễn giải | Điểm khởi đầu tốt |
|---|---|---|
| NFSv3 / NFSv4 | Hai phiên bản của giao thức NFS. VAST cho biết NFSv3 nhanh hơn. | NFSv3, trừ khi khách hàng cần NFSv4 |
| S3 | Truy cập đối tượng qua HTTP. Không cần mount. | |
| **Số đường truyền mỗi máy (nconnect)** (Paths per machine) | Số kết nối TCP mà một mount sử dụng. Một kết nối mang khoảng 2.5 GB/s, nên card mạng nhanh cần nhiều kết nối. | 8 cho mỗi card 100 Gb. Linux client cho phép tối đa 16; driver VAST NFS cho phép tới 64. |
| Multipath (**remoteports**, **Dùng mọi VIP** / Use all VIPs) | Với driver VAST NFS, một mount dùng mọi địa chỉ của pool, nên mọi CNode đều làm việc. Không có driver, một mount chỉ giao tiếp với một CNode. | Bật, khi mọi máy đều có driver VAST NFS |
| Mọi cổng dữ liệu (**localports**) | Với driver VAST NFS, mount gửi các kết nối qua từng cổng dữ liệu đã liệt kê của máy. Nếu không, máy chỉ dùng một cổng, nên máy có hai cổng 200 Gb dừng ở tốc độ một cổng (khoảng 22 GB/s). Cổng dữ liệu của từng máy được tìm ngay trước khi mount (ip -br addr, ibdev2netdev, ip route get) và hiện trong console; nhật ký chạy hiện lệnh mount cuối cùng của từng máy; để cố định các cổng, dùng Mạng và mount › Cổng dữ liệu: **Tìm cổng dữ liệu** (Find data ports) điền vào ô của từng máy và **Lưu cổng dữ liệu** (Save data ports) giữ lại các cổng đó (**Áp dụng cổng cục bộ** (Apply local ports) làm cả hai trong một lần bấm), và giá trị đã lưu được ưu tiên (xóa trống ô rồi lưu để quay lại tìm cổng ở mỗi lần mount). Máy còn cần cấu hình ARP cho nhiều cổng (cả TCP và RDMA): **Đặt ARP** (Set ARP) ở Cổng dữ liệu hiện chính xác các lệnh sysctl và chạy chúng sau khi bạn xác nhận, còn **Gỡ ARP** (Remove ARP) khôi phục các giá trị cũ. Với TCP, máy còn cần định tuyến theo nguồn. Với RDMA, danh sách là tên giao diện của từng máy (vd. ens3f0np0~ens3f1np1, các card có cổng RDMA Up); nconnect ít nhất 16 mỗi cổng. | Bật, khi mọi máy có từ hai cổng dữ liệu trở lên và có driver VAST NFS |
| **spread_reads, spread_writes** | Cho phép thao tác đọc và ghi của một tệp dùng mọi kết nối. Chỉ NFSv3. | Bật cho NFSv3 khi có driver |
| **Đọc trước (KB)** (Read-ahead) | Lượng dữ liệu máy đọc trước với tệp lớn. Chỉ đọc qua bộ đệm (buffered) mới dùng. | 4096 trở lên; ứng dụng dùng 16384 |

**Thế nào là đạt.** **Đã mount trên N / N** (Mounted on N of N). Kết quả kiểm tra hiển thị số đường truyền mỗi máy
và **phân tán trên mọi địa chỉ kiểm thử** (spread over every test address). Bấm **Xong: đến kế hoạch kiểm thử**
(Done: go to test plans).

---

<a id="4-test-plans"></a>

## 4. Kế hoạch kiểm thử

### 4.1 Kế hoạch kiểm thử là gì

**Kế hoạch kiểm thử** (test plan) là tập hợp các mục tiêu mà khách hàng quan tâm. Kế hoạch cũng xác định:

- **công cụ kiểm thử**: elbencho hoặc fio;
- các **máy** tạo tải (máy đầu tiên được đánh dấu là máy điều phối);
- các **bước kiểm tra** trước mục tiêu: kiểm tra môi trường, và vperfcheck nếu bạn muốn.

**Mục tiêu** (goal) là một chỉ số cần đo, kèm mức đích. Mục tiêu gồm bốn phần:

| Phần | Ví dụ |
|---|---|
| Giao thức | NFSv3, NFSv4 hoặc S3 |
| Đo gì (vùng đo) | thông lượng đọc, thông lượng ghi, IOPS đọc, IOPS ghi |
| Mức đích (tối thiểu) | 20 GB/s |
| Số phút | 12 |

Mỗi lần chỉ chạy một kế hoạch kiểm thử.

### 4.2 Tạo kế hoạch mới (`#/site/plans/new`)

1. Vào **Kế hoạch kiểm thử** và bấm **Kế hoạch mới** (New plan).
2. **1 · Bắt đầu từ** (1 · Start from): chọn một kế hoạch có sẵn, hoặc **Kế hoạch trống** (Empty plan).

   | Kế hoạch có sẵn | Mục tiêu |
   |---|---|
   | Throughput baseline (mốc thông lượng) | Thông lượng ghi và đọc NFSv3 |
   | Small random I/O (IOPS) | Ghi và đọc ngẫu nhiên 4 KiB trên NFSv3 |
   | Full acceptance test (nghiệm thu đầy đủ) | Thông lượng và IOPS NFSv3, sau đó thông lượng S3 |
   | NFSv3 against NFSv4 | Cùng các mục tiêu đọc và ghi trên cả hai phiên bản NFS |

3. **2 · Tên, công cụ và máy** (2 · Name, tool and machines): nhập **Tên kế hoạch** (Plan name), chọn **Công cụ kiểm
   thử** (Test tool), đánh dấu các **Máy**. Giữ nguyên dấu chọn **Kiểm tra môi trường**. Đánh dấu **Kiểm tra sức khỏe
   VAST (vperfcheck)** cho kế hoạch đầu tiên của một site.
4. **3 · Mục tiêu** (3 · Goals): nhập mức đích cho từng mục tiêu. Đặt số phút (xem 4.4).
5. Bấm **Tạo kế hoạch** (Create plan).

**Mức đích lấy từ đâu.** Dùng số liệu sizer của khách hàng. Nếu site có số liệu kỳ vọng (đặt trên màn hình **Báo
cáo**, mục **Số liệu kỳ vọng** / Expected figures), mức đích thông lượng sẽ được điền từ đó. Kế hoạch không có mức
đích sẽ bị từ chối kèm thông báo rõ ràng.

Bạn cũng có thể bắt đầu từ **Mẫu kế hoạch** (Plan templates) (`#/templates`) trong menu bên của Tất cả site. Bấm
**Dùng trong site này** (Use in this site).

**Chạy kế hoạch từ màn hình kế hoạch.** Thanh ở dưới cùng hiển thị **Tổng thời gian ước tính** (Estimated total
time), **Cài đặt đề xuất**, **Lưu** và **Chạy kế hoạch**. **Chạy kế hoạch** lưu thay đổi của bạn trước, rồi bắt đầu
lần chạy và mở màn hình chạy trực tiếp. Khi kế hoạch chưa chạy được, nút có màu xám và một dòng bên dưới cho biết lý
do, kèm liên kết khi cần. Ví dụ:

- **Hãy đánh dấu ít nhất một máy trong mục Máy.**
- **Lần kiểm tra môi trường gần nhất phát hiện vấn đề.** Hãy khắc phục, hoặc đánh dấu **Kiểm tra môi trường** để kế
  hoạch kiểm tra trước.
- Một kế hoạch khác hoặc một lần kiểm tra đang chạy trên site này. Mỗi lần chỉ chạy một bài kiểm thử.

Trong khi kế hoạch chạy, nút hiển thị **Đang chạy…** (Running…) và mở màn hình chạy trực tiếp.

### 4.3 elbencho hay fio

| | elbencho (khuyên dùng) | fio |
|---|---|---|
| Cách chạy | Mọi máy chạy như một bài kiểm thử, từ máy điều phối | Mỗi máy chạy cùng lúc một job fio cố định; kết quả được cộng dồn |
| Tinh chỉnh | Tự tinh chỉnh qua từng vòng: số luồng, độ sâu hàng đợi, kích thước khối | Không tinh chỉnh: cài đặt cố định cho mỗi mục tiêu |
| Số liệu ổn định và độ dao động | Có | Có: 3 vòng định giờ |
| NFSv3, NFSv4 | Có | Có |
| S3 | Có | Không |
| Độ trễ | Có: trung bình và từ p50 đến p99.9 cho mỗi vòng và mỗi mục tiêu (từ 2.1.15) | Có: trung bình |
| Trong báo cáo | Có | Có (số liệu của lần chạy định giờ) |

Hãy chọn elbencho trừ khi khách hàng yêu cầu fio. Mục tiêu S3 luôn cần elbencho.

### 4.4 Thời gian cho mục tiêu: số phút đổi được bao nhiêu vòng

Bộ tinh chỉnh làm việc theo **vòng** (round). Mỗi vòng chạy một bộ cài đặt trong khoảng **Độ dài vòng (giây)** (Round
length (seconds)), mặc định 60 s. Số phút của mục tiêu chia cho độ dài vòng xấp xỉ bằng số vòng mục tiêu đó có.

Một mục tiêu thông lượng cần khoảng 10 đến 12 vòng: một vòng mốc cơ sở, 1 đến 3 bước thay đổi số luồng, 1 đến 3 bước
thay đổi độ sâu hàng đợi, 3 kích thước khối, 1 vòng đọc qua bộ đệm và ít nhất 2 vòng với cài đặt tốt nhất để có số
liệu ổn định.

Trong các bảng **Vòng** (Rounds) (ở Chạy trực tiếp và ở trang kết quả của từng mục tiêu), vòng mốc cơ sở được tô màu
hổ phách. Nhãn xanh **spread_reads + spread_writes** đánh dấu các vòng mà mount NFS có các tùy chọn đó, và nhãn **so
sánh** (comparison) đánh dấu các vòng của phép so sánh có / không có spread_reads và spread_writes.

Từ 2.1.17, bộ tinh chỉnh kiểm tra xem các vòng với cài đặt đã giữ có khớp nhau không. Khi chúng chênh nhau hơn 10 %,
bộ tinh chỉnh chạy thêm tối đa 2 vòng cùng cài đặt. Khi có từ 4 vòng trở lên, một vòng lệch hơn 20 % so với giá trị
giữa của các vòng còn lại sẽ không được tính vào số liệu ổn định và được đánh dấu **ngoại lai** (outlier). Mục tiêu
có các vòng vẫn dao động hơn 10 % sẽ hiện **đạt, chưa nhất quán** (met, not consistent). Mỗi vòng cũng hiện lưu lượng
của từng cổng dữ liệu trên mỗi máy dưới **Bị giới hạn bởi** (Limited by), đo trên máy; cổng gần như không có lưu lượng
được tô đỏ và được nêu tên trong nhật ký.

Trước các phép đọc diễn ra sau khi ghi, lần chạy chờ cluster ổn định: ít nhất 30 s cho mỗi TB đã ghi (cluster chuyển
dữ liệu mới ghi sang flash ở chế độ nền), rồi chờ đến khi VMS cho thấy cluster gần như rảnh, tối đa bằng **Thời gian
chờ tối đa để cluster ổn định trước khi đọc** (Longest wait for the cluster to settle before reads) của kế hoạch (mặc
định 600 s, trong **Thêm cài đặt** / More settings). Chạy trực tiếp hiện thời gian chờ và số liệu hiện tại của cluster.
**Số tệp trong bộ dữ liệu** (Files in the dataset) trong thẻ cài đặt elbencho đặt số tệp mà bộ dữ liệu Tự động dùng
(0 = tự động).

**Thời gian tối thiểu khuyên dùng cho mỗi mục tiêu:**

| Mục tiêu | Số phút |
|---|---|
| Thông lượng (đọc hoặc ghi) | 12 |
| IOPS (đọc hoặc ghi) | 8 |

Các kế hoạch có sẵn bắt đầu với 8 đến 10 phút. Hãy nâng mục tiêu thông lượng lên 12 phút cho các kết quả sẽ báo cáo.
Giữ độ dài vòng từ 60 s trở lên.

#### Cài đặt elbencho: Tự động hoặc Thủ công

Thẻ **Cài đặt elbencho** nằm dưới **Mục tiêu**. **Tự động** (mặc định) để ứng dụng chọn số luồng, độ sâu hàng đợi và
kích thước khối cho từng mục tiêu rồi tinh chỉnh; các ô có màu xám và hiện giá trị lần chạy trước đã chọn. **Thủ công**
chạy mọi mục tiêu đúng với giá trị bạn nhập, không tinh chỉnh: **--iodepth**, **--size** (GiB mỗi tệp), **-b** (kích
thước khối), **--threads** (mỗi máy: 256 trên 2 máy là 512 luồng), **--direct**, **--rand**, số tệp và tên tệp (file1,
file2 …), và **--blockvarpct** (100 = dữ liệu ngẫu nhiên mới ở mọi khối, để nén và khử trùng lặp không làm nhỏ dữ liệu
ghi). Thẻ hiện tổng dữ liệu (100 tệp × 40 GiB = 3,91 TiB), kiểm tra với giới hạn dung lượng và hiện lệnh ghi, đọc cuối cùng.

Ở chế độ Tự động cũng vậy, mọi lần ghi đều có `--blockvarpct 100`, và nhật ký chạy hiện lệnh mount của từng máy (có `localports=` khi bật).

**So sánh có và không có spread_reads và spread_writes** (NFSv3, cần driver VAST NFS): sau các mục tiêu NFSv3, ứng dụng
mount lại với cài đặt còn lại và chạy cài đặt tốt nhất của mỗi mục tiêu thêm 3 lần. Kết quả mục tiêu hiện hai con số cạnh
nhau. Cài đặt nhanh hơn (trung bình ít nhất 3 %) được lưu vào kế hoạch và dùng từ lần chạy sau; bạn cũng có thể tự đặt
trong cùng thẻ.

### 4.5 Cài đặt đề xuất (`#/site/plan/<id>/suggest`)

**Việc nó làm.** Biến các thực tiễn kiểm thử tốt nhất của VAST thành đề xuất cho kế hoạch này. Dùng những gì lần
kiểm tra môi trường gần nhất phát hiện: số nhân, bộ nhớ, card mạng và driver NFS của các máy.

**Việc bạn làm.**

1. Trên kế hoạch, bấm **Đề xuất cài đặt** (Suggest settings). Nếu hiển thị **Chưa kiểm tra môi trường** (No
   environment check yet), hãy bấm **Chạy kiểm tra môi trường** trước. Sau đó bấm **Tìm lại** (Find again).
2. Đọc từng đề xuất:
   - **Lý do** (Why): lý do trong một hoặc hai câu.
   - **Hiện tại** (Now) và **Đề xuất** (Suggested): giá trị hiện tại và giá trị đề xuất.
   - **Nguồn** (Sources): trang VAST hoặc tài liệu công cụ làm căn cứ.
   - **chưa xác minh** (unverified): chúng tôi chưa xác nhận được điều này từ nguồn chính thức. Hãy tự cân nhắc.
3. Bấm **Áp dụng** (Apply) trên một đề xuất, hoặc **Áp dụng mọi thay đổi (N)** (Apply all changes (N)). Các thay đổi
   được lưu trong kế hoạch.
4. Nếu ứng dụng báo **Một số mức đích vượt quá khả năng của cấu hình này** (Some targets are above what this setup
   can reach), hãy đọc giới hạn. Sau đó:
   - bấm **Dùng mục tiêu thực tế** (Use realistic goals) để hạ mức đích xuống mức cấu hình có thể đạt; hoặc
   - thêm máy để thấy khả năng thực của cluster.

**Thế nào là đạt.** Chỉ còn các mục **ok** và **info**, hoặc bạn biết vì sao một mục **thay đổi** (change) không áp
dụng được.

Lý do và nguồn được giải thích trong [docs/v2/vast-testing-best-practices.md](vast-testing-best-practices.md).

---

<a id="5-run-a-plan"></a>

## 5. Chạy một kế hoạch

Mở kế hoạch và bấm **Chạy kế hoạch** (Run plan). Bạn cũng có thể chỉ chạy một mục tiêu: **Chỉ chạy một mục tiêu**
(Run one goal only). Ứng dụng sẽ hỏi trước. Dữ liệu kiểm thử được ghi lên cluster và xóa sau đó. Các máy được khôi
phục như ban đầu.

### 5.1 Kiểm tra môi trường (`#/site/preflight`)

**Việc nó làm.** Đây là bước đầu tiên của mọi kế hoạch. Bước này kiểm tra máy, mạng, mount, dung lượng và cluster, để
số liệu công bằng và lần chạy có thể lặp lại. Chỉ đọc. Không thay đổi gì.

**Kết quả có ba mức:**

| Mức | Ý nghĩa | Việc bạn làm |
|---|---|---|
| **Đạt** (Passed) | Mọi thứ ổn | Không cần làm gì |
| **Nên xem lại** (Worth a look) | Kế hoạch chạy được, nhưng kết quả có thể thấp hơn khả năng | Đọc và sửa nếu được |
| **Đang chặn** (Blocking) | Kế hoạch sẽ không bắt đầu | Sửa lỗi, rồi bấm **Kiểm tra lại** (Check again) |

**Các lỗi chặn thường gặp và cách sửa:**

| Lỗi chặn | Cách sửa |
|---|---|
| Một máy chưa kết nối | **Máy › Kết nối tất cả** |
| Thiếu công cụ (elbencho, fio) | **Máy › Gói còn thiếu › Cài tất cả gói còn thiếu** |
| Điểm mount đang được dùng hoặc không trống | **Mạng và mount › Unmount**, hoặc chọn điểm mount khác trong **Thêm cài đặt** (More settings) của kế hoạch |
| nconnect trên 16 khi không có driver VAST NFS | Giảm **Số đường truyền mỗi máy (nconnect)** xuống 16, hoặc cài driver |
| Hai máy là cùng một host | Gỡ máy trùng ở màn hình **Máy** |
| Vùng kiểm thử không có trên cluster (lỗi "View 404") | Thiết lập lại vùng kiểm thử ở màn hình **Vùng kiểm thử** |
| Có giới hạn tốc độ (QoS) trên thư mục | **Vùng kiểm thử › Giới hạn tốc độ › Gỡ để kiểm thử** |

Màn hình kiểm tra còn hiển thị:

- **Cài đặt mount cho các máy này** (Mount settings for these machines): bấm **Dùng trong kế hoạch** (Use these in the
  plan) để lưu.
- **Mục tiêu so với khả năng của phần cứng** (Goals against what the hardware allows): con số thực tế cho từng mục
  tiêu và yếu tố giới hạn nó. Bấm **Dùng mục tiêu thực tế** để hạ mức đích.
- **Bài kiểm thử sẽ làm gì** (What the test will do) và **Sau kế hoạch** (After the plan): những gì được ghi và những
  gì được khôi phục.
- **Kích thước phần tải lên S3** (S3 upload part size) (kế hoạch S3): kích thước của đối tượng kiểm thử và kích thước
  phần mà các lần ghi S3 dùng. S3 cho phép tối đa 10,000 phần cho mỗi đối tượng, nên đối tượng lớn cần phần lớn; ứng
  dụng tự chọn kích thước cho bạn.

Bạn cũng có thể chạy kiểm tra môi trường mà không cần kế hoạch: **Mạng và mount › Kiểm tra cho site này**.

### 5.2 vperfcheck: kiểm tra sức khỏe của VAST (`#/site/vperfcheck`)

**Việc nó làm.** vperfcheck là công cụ kiểm thử của chính VAST. Công cụ chạy các hồ sơ chuẩn (thông lượng tệp lớn,
I/O ngẫu nhiên nhỏ, độ trễ) từ máy điều phối trên mọi máy. Kết quả cho thấy cluster làm được gì từ các máy này. Nhờ
đó, có thể phân biệt con số elbencho hoặc fio thấp với sự cố của cluster.

**Khi nào chạy.** Một lần cho mỗi site, trước kế hoạch đầu tiên, và chạy lại sau khi thêm máy. Đánh dấu **Kiểm tra
sức khỏe VAST (vperfcheck)** trong kế hoạch, hoặc mở màn hình từ **Kế hoạch kiểm thử › Kiểm tra sức khỏe VAST**.

**Việc bạn làm.**

1. Mở console của các máy trước. vperfcheck chạy qua các console này.
2. Trong **Thiết lập vperfcheck** (Set up vperfcheck), bấm **Cài đặt hoặc cập nhật** (Install or update).
3. **Máy điều phối có thể đăng nhập vào các máy khác** (The coordinator can sign in to the others): bấm **Thiết
   lập**, rồi **Kiểm thử** (Test). Thao tác này tạo tin cậy SSH từ máy điều phối tới các máy khác bằng khóa riêng
   của nó. Không thay đổi gì khác.
4. Bấm **Kiểm tra trước** (Pre-check). Bước này cho biết còn thiếu gì.
5. **Bộ dữ liệu** (Dataset): dùng **Chuẩn bị tự động** (Prepare automatically) lần đầu, và sau khi thêm máy.
6. Bấm **Chạy vperfcheck** (Run vperfcheck). Console của máy điều phối hiển thị từng bước.
7. **Gói kết quả cho bộ phận hỗ trợ VAST** (Results package for VAST support) tải xuống tệp `.tar.gz` nếu bộ phận hỗ
   trợ VAST yêu cầu.

Các bước thiết lập, **Kiểm tra trước** và lần chạy vẫn tiếp tục trong ứng dụng nếu bạn tải lại trang hoặc mở màn hình
khác. Quay lại màn hình này để xem mọi bước cho đến lúc đó.

### 5.3 Chạy trực tiếp (`#/site/run`)

**Việc nó làm.** Hiển thị lần chạy theo thời gian thực. Bạn có thể đóng trang, tải lại trang hoặc mở màn hình khác;
lần chạy vẫn tiếp tục. Khi bạn quay lại, màn hình chạy trực tiếp hiển thị mọi thứ đến lúc đó: biểu đồ, mục tiêu và
vòng, thời gian và nhật ký. Menu bên hiển thị những gì đang chạy trên mọi màn hình, kèm liên kết để quay lại. Console
cũng vẫn mở, và kết nối lại với nội dung đã hiển thị trước đó.

**Những gì bạn thấy:**

- **Tiến độ** (Progress): danh sách bước. Các bước kiểm tra trước, sau đó từng mục tiêu.
- **Hiện tại** (Now): mục tiêu đang chạy.
- **Vòng cuối** (Last round): con số của vòng gần nhất, và khoảng cách tới mục tiêu (**N% mục tiêu** / N % of the
  goal).
- **Ổn định đến hiện tại** (Steady so far): giá trị giữa của các vòng với cài đặt tốt nhất. Cho đến khi có hai vòng
  cùng cài đặt, ô này hiển thị vòng tốt nhất đến hiện tại.
- **Máy hiện tại** (Machines now): lưu lượng các máy gửi đi và lưu lượng cluster ghi nhận.
- **Tốc độ theo thời gian** (Speed over time): biểu đồ của các máy và cluster, có vạch đánh dấu cho mỗi vòng.
- **Vòng** (Rounds): bảng mỗi vòng một hàng: giao thức, vùng đo, số luồng, độ sâu hàng đợi, kích thước khối, kết quả,
  độ trễ trung bình, p99 và **so với mục tiêu** (vs goal). Dưới **Bị giới hạn bởi** (Limited by) là lưu lượng của
  từng cổng dữ liệu trên mỗi máy trong vòng đó (màu đỏ: cổng gần như không có lưu lượng). Các nhãn: **mốc cơ sở**
  (baseline, lần đo đầu tiên của mục tiêu, tô màu hổ phách), **spread_reads + spread_writes** (mount NFS có các tùy
  chọn đó), **so sánh** (comparison, một vòng của phép so sánh có / không có spread_reads và spread_writes) và **ngoại
  lai** (outlier, không tính vào số liệu ổn định). Chú giải nằm dưới bảng.
- **Vì sao bộ tinh chỉnh làm như vậy** (Why the tuner did what it did): mỗi bước một dòng, kèm lý do.
- **Lệnh** (Commands): mỗi lệnh (elbencho, fio, vperfcheck, iperf3, mount) nằm trên một thẻ, mỗi dòng một nhóm tùy
  chọn, kèm các cài đặt chính bằng lời đơn giản (ví dụ "16 luồng mỗi máy"). **Hiện trên một dòng** (Show as one line)
  hiển thị lệnh đúng như khi gõ; **Sao chép lệnh** (Copy the command) luôn sao chép lệnh trên một dòng. **Hiện tất cả
  thành một dòng** (Show all as one line) và **Hiện tất cả nhiều dòng** (Show all as multiline) chuyển mọi thẻ cùng
  lúc; lựa chọn được giữ lại.
- **Nhật ký đầy đủ** (Full log): mọi dòng của lần chạy kèm thời gian. **Sao chép** (Copy) đưa toàn bộ nhật ký vào bộ
  nhớ tạm; **Xuất ra .txt** (Export to .txt) lưu nhật ký thành `vast-test-bench-log-<site>-<plan>-<run id>.txt`.

**Thời gian chờ trước khi đọc.** Trước các phép đọc diễn ra sau khi ghi, lần chạy chờ cluster ổn định (xem 4.4). Ô
**Thời gian** (Time) hiện **đang chờ cluster ổn định trước khi đọc** (waiting for the cluster to settle before reads),
kèm số liệu hiện tại của cluster từ VMS. Nhật ký cho biết đã chờ bao lâu và đã thấy gì.

**Các dòng Lý do.** Bộ tinh chỉnh thay đổi từng cài đặt một và chỉ giữ lại nếu có ích. Mỗi dòng cho biết nó đã thử gì
và kết quả ra sao:

| Thứ được thử | Diễn giải |
|---|---|
| Số luồng (threads) | Thêm worker song song trên mỗi máy. Mức song song thấp là nguyên nhân phổ biến nhất gây kết quả kém. |
| Độ sâu hàng đợi (queue depth) | Thêm yêu cầu đang xử lý đồng thời cho mỗi worker. |
| Kích thước khối (block size) | Kích thước mỗi lần đọc hoặc ghi: khối lớn cho thông lượng, 4 KiB cho IOPS. Kích thước lớn được thử trước. |
| Vòng đọc qua bộ đệm | Một vòng đọc không dùng direct I/O, để tính năng đọc trước của máy hỗ trợ (chỉ với thông lượng đọc). |

**Quy tắc 3 %.** Một thay đổi chỉ được giữ nếu tốt hơn ít nhất 3 % so với kết quả tốt nhất hiện có. Mức tăng nhỏ hơn
không đáng với tải thêm. Ví dụ (bản tiếng Anh; ứng dụng hiển thị các dòng này bằng ngôn ngữ bạn chọn):

```
threads 32 → 64: 31.2 GB/s, +8.1 % - kept (at least 3 % better)
queue depth 4 → 8: 31.9 GB/s, 2.2 % better but under the 3 % bar - dropped
```

Nghĩa là: tăng số luồng từ 32 lên 64 cho 31.2 GB/s, tốt hơn 8.1 % nên được giữ; tăng độ sâu hàng đợi từ 4 lên 8 chỉ
tốt hơn 2.2 % nên bị bỏ.

Khi thời gian của mục tiêu gần hết, bộ tinh chỉnh lặp lại cài đặt tốt nhất. Các vòng đó tạo nên số liệu ổn định.

**Các nút trong khi chạy:**

| Nút | Việc nó làm |
|---|---|
| **Chuyển sang mục tiêu tiếp theo** (Skip to next goal) | Kết thúc mục tiêu hiện tại sau vòng này và chuyển tiếp |
| **Chuyển sang giao thức tiếp theo** (Skip to next protocol) | Kết thúc các mục tiêu của giao thức này sau vòng này |
| **Dừng và khôi phục máy** (Stop and put machines back) | Kết thúc vòng đang chạy. Sau đó xóa dữ liệu kiểm thử, khôi phục đọc trước và gỡ các mount kiểm thử. Các mục tiêu chưa xong được đánh dấu là bỏ qua. |

**Đề xuất mount lại.** Nếu một mục tiêu dưới mức đích và chưa có gì bị dùng hết (CPU máy, mạng, QoS, cluster), bộ
tinh chỉnh có thể đề nghị mount lại NFS với nhiều kết nối hơn. Bấm **Duyệt và mount lại** (Approve and remount), hoặc
**Bỏ qua** (Skip). Nếu bạn không làm gì, đề xuất sẽ tự động bị bỏ qua sau thời gian hiển thị.

**Thế nào là đạt.** Mỗi mục tiêu kết thúc với **đạt** (met) hoặc **không đạt** (missed), kèm số liệu ổn định từ 2 vòng
trở lên.

### 5.4 Lần chạy fio

Mục tiêu fio chạy 3 vòng định giờ với cài đặt cố định, trên mọi máy cùng lúc. Kết quả của mỗi vòng được cộng dồn
trên các máy. Số liệu của mục tiêu là giá trị giữa của 3 vòng, kèm độ dao động. Không có tinh chỉnh và không có dòng
Lý do. Mở **Theo dõi một máy** (Watch a machine) để xem fio hoạt động.

fio dùng mount của site (từ **Mạng và mount**). Hãy mount thư mục kiểm thử ở đó trước khi chạy kế hoạch fio.

---

<a id="6-read-the-results"></a>

## 6. Đọc kết quả

Mở **Kết quả** (Results) (`#/site/results`) trong menu bên. Mỗi mục tiêu hiển thị số liệu ổn định sẽ đưa vào báo
cáo. Thông lượng là tổng trên mọi máy. Đơn vị theo hệ thập phân: 1 GB/s = 1000 MB/s.

### 6.1 Số liệu ổn định và vòng tốt nhất

| Con số | Là gì | Dùng cho |
|---|---|---|
| **Kết quả ổn định** (Steady result, tức số liệu ổn định) | Giá trị giữa (trung vị) của các vòng dùng cài đặt tốt nhất | Báo cáo và khách hàng |
| **Vòng đơn tốt nhất** (Best single round) | Vòng đơn cao nhất | Chỉ để tham khảo |

Một vòng may mắn không phải con số công bằng. Số liệu ổn định mới là con số công bằng.

**Hãy nhắm tới 3 vòng với cài đặt tốt nhất.** Nếu xuất hiện **Chỉ một vòng dùng cài đặt tốt nhất** (Only one round
used the best settings), con số đó là vòng đơn tốt nhất, không phải số liệu ổn định. Hãy cho mục tiêu thêm thời gian
và chạy lại.

### 6.2 Độ dao động: con số có lặp lại được không?

**Các vòng dao động** (Rounds varied by, tức độ dao động) = (cao nhất − thấp nhất) ÷ cao nhất, tính trên các vòng với
cài đặt tốt nhất.

| Độ dao động | Ý nghĩa | Việc bạn làm |
|---|---|---|
| 5 % trở xuống | Lặp lại được | Báo cáo con số |
| 5 % đến 10 % | Tương đối ổn định | Chạy lại mục tiêu để xác nhận trước khi báo cáo |
| Trên 10 % | Lớn | Có thể có tác vụ khác đã dùng cluster hoặc mạng. Tìm nguyên nhân, rồi chạy lại mục tiêu. |
| "–" hoặc "0.0 %" với một vòng | Chưa đo | Một vòng không có độ dao động. Hãy cho mục tiêu thêm thời gian. |

Từ 2.1.17, bộ tinh chỉnh tự kiểm tra điều này: các vòng dao động hơn 10 % được chạy thêm tối đa 2 vòng, một vòng lệch
hơn 20 % so với các vòng khác sẽ không được tính và được đánh dấu **ngoại lai** (outlier), và mục tiêu có các vòng vẫn
dao động hơn 10 % sẽ hiện **đạt, chưa nhất quán** (met, not consistent) thay vì **đạt** (met).

### 6.3 Đạt hay không đạt, và "Bị giới hạn bởi"

Mục tiêu **đạt** (met) khi số liệu ổn định chạm mức đích. Ngược lại là **không đạt** (missed, hiển thị **dưới mục
tiêu** / below goal).

Màn hình **Kết quả mục tiêu** (Goal result) (`#/site/goal/...`) cho biết **Điều gì đã kìm hãm** (What held it back):

| Bị giới hạn bởi (Limited by) | Diễn giải | Việc làm tiếp |
|---|---|---|
| Mạng máy khách (Client network) | Card mạng của các máy đã đầy | Thêm máy, hoặc dùng card nhanh hơn |
| Cổng dữ liệu của một máy (đo được) | Một cổng dữ liệu của một máy đã chạy hết tốc độ đường truyền, đo trên máy. "… gần như không có lưu lượng" (carried almost nothing) nghĩa là máy chỉ dùng một cổng. | Bật localports, bấm **Áp dụng cổng cục bộ** (Apply local ports) và **Đặt ARP trên tất cả** (Set ARP on all) ở Mạng và mount › Cổng dữ liệu, rồi chạy lại |
| CPU máy khách (Client CPU) | Các máy cạn CPU trước khi cluster bận | Thêm máy; thử RDMA |
| Giới hạn QoS (QoS limit) | Giới hạn tốc độ trên thư mục đã chặn kết quả | Gỡ giới hạn tốc độ ở màn hình **Vùng kiểm thử**. Nhãn này chỉ hiện khi kết quả gần chạm giới hạn. |
| Có lẽ là cluster (ước tính) (Probably the cluster (an estimate)) | Kết quả xấp xỉ số liệu kỳ vọng của cluster lấy từ cài đặt Báo cáo hiệu năng (Performance report). Đây không phải số đo trên cluster. | Kiểm tra số liệu kỳ vọng bằng VAST sizer; xem tải của các CNode trong VMS |
| Chưa có gì bị dùng hết (Nothing full yet) | Chưa có gì đầy: CPU máy, mạng, QoS và cluster | Thêm luồng hoặc thêm máy có thể cho con số cao hơn; chấp nhận đề xuất mount lại |

### 6.4 Lặp lại một mục tiêu và so sánh

- Trên màn hình **Kết quả mục tiêu**, bấm **Chạy lại mục tiêu này** (Run this goal again). Chỉ chạy mục tiêu đó, với
  cài đặt của kế hoạch.
- Trên **Kết quả**, **So sánh các lần chạy** (Compare runs) hiển thị các lần chạy của một mục tiêu cạnh nhau. Con số
  nên giữ vững qua các lần chạy. **Hiện tất cả mục tiêu** (Show all goals, lựa chọn đầu tiên) hiện mọi mục tiêu trong
  một khung nhìn: mỗi mục tiêu một nhóm, mỗi lần chạy một cột, mỗi nhóm có đường mục tiêu nét đứt riêng. Các mục tiêu
  thông lượng dùng chung một thang đo; mục tiêu IOPS có khung riêng.
- **Để lặp lại chính xác** (To repeat this exactly) hiển thị công cụ, cài đặt tốt nhất tìm được và toàn bộ **Lệnh**
  (Command). Bấm **Sao chép lệnh** (Copy command) để chạy thủ công cùng bài kiểm thử.

Lưu ý: "Chạy lại mục tiêu này" tinh chỉnh lại từ đầu, nên có thể chọn cài đặt tốt nhất khác. Hãy so sánh
số liệu ổn định, không so sánh cài đặt.

### 6.5 Độ trễ

Từ 2.1.15, mọi lần đọc và ghi của elbencho đều chạy với `--lat --latpercent --latpercent9s 1`. Mỗi vòng giữ độ trễ
trung bình và các phân vị của nó (p1, p50, p75, p99, p99.9). Độ trễ của một mục tiêu là giá trị giữa của các vòng với
cài đặt tốt nhất, cũng chính là các vòng tạo nên số liệu ổn định. Chạy trực tiếp hiện độ trễ trung bình và p99 cho mỗi
mục tiêu và mỗi vòng; trang kết quả của mục tiêu hiện trung bình, p50, p99, p99.9 và giá trị cao nhất. p99 nghĩa là 99
trên 100 lần đọc hoặc ghi hoàn tất ít nhất nhanh như vậy. Mục tiêu fio báo cáo độ trễ trung bình. elbencho cũ không có
`--latpercent9s` sẽ chạy không có số liệu độ trễ, và nhật ký chạy sẽ báo điều đó.

Thẻ **Nhật ký đầy đủ** (Full log) của Chạy trực tiếp có **Sao chép** (Copy) và **Xuất ra .txt** (Export to .txt) cho toàn
bộ nhật ký kèm thời gian.

### 6.6 Tải số liệu xuống

**Tải dạng CSV** (Download as CSV) và **Tải dạng JSON** (Download as JSON) lưu số liệu của các mục tiêu đang hiển thị.

---

<a id="7-report-and-present"></a>

## 7. Báo cáo và trình bày

Mở **Báo cáo** (Reports) (`#/site/report`).

1. **1 · Nội dung đưa vào** (1 · What goes in): đánh dấu các lần chạy kế hoạch. Lần chạy mới nhất của mỗi kế hoạch
   đã được đánh dấu sẵn. Chỉ đánh dấu **Thêm cả mọi vòng tinh chỉnh của các lần chạy này** (Also add every tuning
   round of these runs) khi cần phụ lục kỹ thuật.
2. **2 · Định dạng và nhãn** (2 · Format and labels): chọn **PowerPoint, cho buổi họp** (PowerPoint, for a meeting),
   **Word, để lưu hồ sơ bằng văn bản** (Word, for a written record), hoặc cả hai. Điền **Tác giả** (Author) và **Nhãn
   sơ đồ mạng** (Network diagram labels). Điền **Số liệu kỳ vọng** cho trang "Ước tính so với thực tế" (Estimated vs
   actual).
3. **3 · Dàn ý** (3 · Outline): kiểm tra các trang. Bấm **Tạo báo cáo** (Make report).

**Mẫu báo cáo.** Báo cáo Word dùng mẫu của site nếu đã tải lên (**Cài đặt site › Chạy và báo cáo** / Site settings ›
Running and reports). Bấm **Tải mẫu khởi đầu** (Download a starter template) để tự tạo mẫu.

**Trình bày trên màn hình.** Bấm **Trình bày trên màn hình** (Present on screen) để mở **Chế độ người trình bày**
(Presenter view) (`#/site/present`): mỗi trang một mục tiêu, kèm mức đích, số liệu ổn định và độ dao động.

**Những gì gửi cho khách hàng.**

- Số liệu ổn định của từng mục tiêu, đạt hay không đạt, độ dao động và cấu hình kiểm thử.
- Không gửi mật khẩu, khóa hay nhật ký.
- Các trang báo cáo hiển thị số liệu ổn định của mỗi mục tiêu: với elbencho là trung vị của các vòng ở cài đặt được
  giữ lại; với fio là số liệu của lần chạy định giờ. Vòng có cài đặt tốt nhất không bao giờ là con số chính.

---

<a id="8-clean-up-and-hand-over"></a>

## 8. Dọn dẹp và bàn giao

Thực hiện các bước sau theo đúng thứ tự.

1. **Đảm bảo không có kế hoạch nào đang chạy.** **Kế hoạch kiểm thử** hiển thị **Đang chạy** (Running now) nếu có.
2. **Khôi phục các máy.** Nếu **Tổng quan** báo **Lần kiểm thử trước để lại thay đổi trên các máy** (The last test
   left changes on the machines), hãy bấm **Khôi phục máy** (Put machines back). Thao tác này dừng các dịch vụ kiểm
   thử còn sót, xóa dữ liệu kiểm thử, khôi phục đọc trước và unmount các mount kiểm thử. Kết quả được giữ lại.
3. **Unmount.** **Mạng và mount › Unmount tất cả** (Unmount all).
4. **Xuất site kèm kết quả.** **Tổng quan › Xuất site › Mọi thứ, kèm kết quả và nhật ký**. Làm việc này trước khi
   xóa bất kỳ kế hoạch nào: xóa kế hoạch sẽ xóa kết quả của nó.
5. **Xóa vùng kiểm thử.** **Dọn dẹp** (Clean up) (`#/site/cleanup`):
   - Nhập tên site và tên vùng kiểm thử.
   - Bấm **Xem trên cluster** (Look on the cluster). Việc xem không thay đổi gì.
   - Đọc **Những gì sẽ bị xóa** (What will be removed). Các mục được xóa từ trên xuống dưới, theo thứ tự ngược với
     khi tạo. Chỉ liệt kê những thứ ứng dụng này đã tạo.
   - Bấm **Xóa khỏi cluster ngay?** (Remove from the cluster now?) và xác nhận. Không thể khôi phục các mục trên
     cluster.
6. **Thùng rác** (Recycle bin). Site được chuyển vào **Thùng rác** (`#/recycle`) cùng kết quả và báo cáo. Sau đó,
   **Chuyển vào Thùng rác** (Move to Trash) đưa thư mục site vào thùng rác của laptop. **Kiểm tra cluster còn sót gì**
   (Check cluster for leftovers) tìm mọi thứ mà lần dọn dẹp trước bỏ sót.

Mọi lần dọn dẹp và xóa đều được ghi trong **nhật ký xóa** (Delete log) trên màn hình Thùng rác.

---

<a id="9-method-why-the-numbers-can-be-trusted"></a>

## 9. Phương pháp: vì sao các con số đáng tin cậy

Ứng dụng tuân theo hướng dẫn benchmark của VAST. Tám quy tắc sau đứng sau mọi số liệu ổn định.

| # | Quy tắc | Vì sao |
|---|---|---|
| 1 | **Khởi động trước.** Một vòng mốc cơ sở chạy trước khi tinh chỉnh, và fio bỏ qua 10 s đầu tiên. | Giai đoạn đầu của bài kiểm thử chậm hơn và không điển hình |
| 2 | **Mỗi vòng ít nhất 60 s.** | Vòng ngắn hơn sẽ đo giai đoạn khởi động và phần burst của QoS |
| 3 | **Bộ dữ liệu đủ lớn.** Khoảng 4 TB cho mỗi DBox, và lớn hơn 2 × tổng bộ nhớ của các máy. | Dữ liệu đọc phải đến từ ổ đĩa, không phải từ SCM hay bộ nhớ của máy |
| 4 | **Direct I/O.** Mọi vòng, trừ một vòng đọc qua bộ đệm. | Con số phản ánh hệ thống lưu trữ, không phải bộ nhớ của máy |
| 5 | **Tắt QoS.** Gỡ giới hạn tốc độ khi kiểm thử. | Giới hạn hoặc burst làm thay đổi con số |
| 6 | **Cùng các máy cho mọi lần chạy.** | Không thể so sánh kết quả từ các máy khác nhau |
| 7 | **Lặp lại và lấy giá trị giữa.** Số liệu ổn định là trung vị của các vòng với cài đặt tốt nhất, kèm độ dao động. | Một vòng may mắn không phải con số công bằng |
| 8 | **Kiểm tra mạng trước.** Kiểm tra môi trường và vperfcheck chạy trước các mục tiêu. | Hệ thống lưu trữ không thể nhanh hơn mạng |

Bộ tinh chỉnh đặt kích thước bộ dữ liệu đọc khoảng 4 TB cho mỗi DBox, và ít nhất gấp đôi bộ nhớ của các máy. Nếu
ghi mất quá lâu, nó ghi ít hơn và nói rõ trong nhật ký lần chạy. Với bài nghiệm thu chính thức, hãy kiểm tra kích
thước bộ dữ liệu ở đó.

Danh sách đầy đủ các quy tắc, kèm nguồn, có trong
[docs/v2/vast-testing-best-practices.md](vast-testing-best-practices.md).

---

<a id="10-troubleshooting"></a>

## 10. Xử lý sự cố

| Triệu chứng | Nguyên nhân có thể | Cách sửa |
|---|---|---|
| Ứng dụng không mở | Thiếu Python hoặc phiên bản quá cũ | Cài Python 3.10 trở lên và khởi động lại |
| **Kiểm tra kết nối** thất bại | VPN tắt, sai địa chỉ, token hết hạn | Kết nối VPN; kiểm tra địa chỉ bằng trình duyệt; lấy token mới |
| "View: GET /views/10/ failed (404)" | Vùng kiểm thử không có trên cluster, ví dụ sau khi cluster được đặt lại | Thiết lập lại vùng kiểm thử ở màn hình **Vùng kiểm thử** |
| Một bước thiết lập dừng: tên đã được dùng | Tên đã được dùng trước đó | **Kiểm tra tên còn trống**, rồi đổi tên vùng kiểm thử |
| Kiểm tra môi trường báo hai máy trùng nhau | Một host được thêm hai lần dưới hai tên | Gỡ một trong hai ở màn hình **Máy** |
| Kế hoạch bị từ chối: không có mức đích | Các mục tiêu không có mức đích và site không có số liệu kỳ vọng | Nhập mức đích cho từng mục tiêu |
| Một máy không kết nối được | Sai địa chỉ, cổng, người dùng hoặc mật khẩu | **Máy › Chi tiết › Thử đăng nhập từng bước** |
| Mount thất bại: "incorrect mount option" | Driver VAST NFS chưa được nạp, hoặc nconnect trên 16 khi không có driver | Cài driver và khởi động lại máy, hoặc giảm nconnect xuống 16 |
| "Stale file handle" | Thư mục bị xóa hoặc tạo lại trên cluster trong khi đang được mount | **Mạng và mount › Unmount tất cả**, rồi **Mount** lại |
| Kết quả thấp với độ dao động trên 10 % | Lưu lượng khác trên cluster hoặc mạng | Kiểm tra lưu lượng khác của cluster trên biểu đồ trực tiếp; chạy lại mục tiêu vào lúc vắng |
| Kết quả thấp, Bị giới hạn bởi: Mạng máy khách | Quá ít máy hoặc card chậm | Thêm máy |
| Kết quả thấp, Bị giới hạn bởi: Chưa có gì bị dùng hết | Quá ít kết nối hoặc luồng | Áp dụng cài đặt đề xuất; chấp nhận đề xuất mount lại; cho mục tiêu thêm thời gian |
| "Chỉ một vòng dùng cài đặt tốt nhất" | Thời gian của mục tiêu quá ngắn | Cho mục tiêu thêm thời gian (12 phút cho thông lượng) |
| Không bắt đầu được bài kiểm thử mới: còn thay đổi trên các máy | Ứng dụng đã dừng giữa chừng một bài kiểm thử | **Tổng quan › Khôi phục máy** |
| Mục tiêu S3 kết thúc "not measured": "multi-part upload would exceed 10,000 parts" | Bản 2.1.3 trở về trước dùng kích thước khối quá nhỏ cho đối tượng S3 lớn | Dùng bản 2.1.4 trở lên; ứng dụng tự chọn kích thước phần. Trong preset **Elbencho S3 Write**, dùng kích thước khối ít nhất bằng kích thước đối tượng ÷ 10,000 |
| **Chạy kế hoạch** có màu xám | Kế hoạch chưa chạy được | Đọc dòng bên dưới nút; dòng đó cho biết lý do và có liên kết tới cách sửa |

**Nhật ký.** **Nhật ký** (`#/site/logs`) liệt kê mọi việc ứng dụng đã làm trên site này. Chọn một nhật ký bên trái để
đọc lệnh và kết quả của nó bên phải. Nhật ký thất bại được đánh dấu và mở ngay tại chỗ lỗi. Dùng **Tìm trong nhật ký
này** (Find in this log), **Ngắt dòng dài** (Wrap long lines), **Sao chép** và **Tải xuống** (Download). Phím mũi tên
lên và xuống di chuyển trong danh sách.

**Mọi lệnh trên các máy** (cuối trang Nhật ký) liệt kê mỗi lệnh mà ứng dụng hoặc một người đã chạy trên máy: các vòng kiểm thử, mount, dò cổng, dịch vụ elbencho, kiểm tra, các nút và dòng gõ trong console. Mỗi dòng hiện thời gian, máy, ai hoặc cái gì bắt đầu (kèm giao thức, mục tiêu và vòng), mã thoát, thời gian và đầu ra khi mở. Lọc theo máy, tìm kiếm hoặc tích **Chỉ lệnh lỗi**. Dòng gõ tại lời nhắc mật khẩu được ghi mà không có nội dung. Thẻ lệnh có **Hiện tất cả thành một dòng** và **Hiện tất cả nhiều dòng**; lựa chọn được giữ lại.

---

<a id="11-glossary"></a>

## 11. Thuật ngữ

| Thuật ngữ | Ý nghĩa |
|---|---|
| **Site** | Một cluster của khách hàng, cùng cài đặt, vùng kiểm thử, máy, kế hoạch kiểm thử và kết quả. Là một thư mục trên laptop của bạn. |
| **Kế hoạch kiểm thử** (Test plan) | Tập hợp các mục tiêu, kèm công cụ kiểm thử, các máy và các bước kiểm tra trước mục tiêu. |
| **Mục tiêu** (Goal) | Một chỉ số cần đo: giao thức, vùng đo (đọc hoặc ghi, thông lượng hoặc IOPS), mức đích và số phút. |
| **Máy** (Machine) | Máy khách kiểm thử: một máy Linux tạo tải lên cluster. |
| **Máy điều phối** (Coordinator) | Máy đầu tiên của kế hoạch. Gửi lệnh tới các máy khác và cộng dồn kết quả. |
| **Vòng** (Round) | Một lần chạy công cụ kiểm thử với một bộ cài đặt, trong khoảng độ dài vòng (mặc định 60 s). |
| **Số liệu ổn định** (Steady figure) | Giá trị giữa (trung vị) của các vòng dùng cài đặt tốt nhất. Đây là con số để báo cáo. |
| **Độ dao động** (Spread) | Mức chênh lệch giữa các vòng đó: (cao nhất − thấp nhất) ÷ cao nhất. Từ 5 % trở xuống là lặp lại được. |
| **Nhóm địa chỉ** (Address pool) | Các VIP của vùng kiểm thử (VIP pool). Các máy truy cập cluster qua các địa chỉ này. |
| **Vùng kiểm thử** (Test area) | Tenant, thông tin đăng nhập, nhóm địa chỉ, thư mục (view) và bucket mà ứng dụng tạo để kiểm thử. |
| **VMS** | VAST Management Service: địa chỉ quản lý và API của cluster. |
| **VIP** | Địa chỉ IP ảo của cluster. Mỗi VIP do một CNode phục vụ. |
| **CNode** | Compute node (nút tính toán) của cluster. Phục vụ các giao thức (NFS, S3). |
| **DBox** | Khung lưu trữ chứa các ổ đĩa. |
| **SCM** | Storage-class memory: bộ đệm ghi tốc độ cao trong các DBox. |
| **QoS** | Giới hạn tốc độ trên thư mục (Max, Burst và Credit). Hãy gỡ khi kiểm thử. |
| **nconnect** | Số kết nối TCP mà một mount NFS sử dụng. Hiển thị là **Số đường truyền mỗi máy** hoặc **Số kết nối mỗi mount** (Connections per mount). |
| **remoteports** | Tùy chọn của driver VAST NFS: một mount dùng mọi VIP của pool (multipath). |
| **spread_reads, spread_writes** | Tùy chọn của driver VAST NFS cho NFSv3: thao tác đọc và ghi của một tệp dùng mọi kết nối. |
| **Đọc trước** (Read-ahead) | Lượng dữ liệu máy đọc trước với tệp lớn. Chỉ đọc qua bộ đệm mới dùng. |
| **Direct I/O** | Đọc và ghi bỏ qua bộ nhớ đệm của máy, để con số phản ánh hệ thống lưu trữ. |
| **Độ sâu hàng đợi** (Queue depth) | Số yêu cầu mà một worker giữ đồng thời đang xử lý. |
| **Luồng** (Threads) | Số worker song song chạy trên mỗi máy. |
| **Kích thước khối** (Block size) | Kích thước mỗi lần đọc hoặc ghi: từ 1 MiB trở lên cho thông lượng, 4 KiB cho IOPS. |
| **Thông lượng** (Throughput) | Lượng dữ liệu mỗi giây (GB/s), với khối lớn. |
| **IOPS** | Số lần đọc hoặc ghi mỗi giây, với khối nhỏ. |
| **elbencho** | Công cụ kiểm thử mà bộ tinh chỉnh sử dụng. Chạy mọi máy như một bài kiểm thử và kiểm thử cả S3. |
| **fio** | Công cụ kiểm thử Linux phổ biến. Trong ứng dụng này, fio chạy một job cố định cho mỗi mục tiêu. |
| **vperfcheck** | Kiểm tra sức khỏe của VAST: các hồ sơ chuẩn chạy bằng elbencho. |
| **Chế độ nâng cao** (Advanced mode) | Hiển thị console, lệnh và cài đặt thô. Bật/tắt ở cuối menu bên. |

---

<a id="12-record-sheet"></a>

## 12. Phiếu ghi chép

Điền một phiếu cho mỗi site và kế hoạch. Lưu cùng báo cáo.

| Mục | Giá trị |
|---|---|
| Tên site | |
| Khách hàng và địa điểm | |
| Người kiểm thử và ngày | |
| Địa chỉ VMS và phiên bản phần mềm | |
| CNode / DBox | |
| Tên vùng kiểm thử và nhóm địa chỉ | |
| Máy (số lượng, số nhân, bộ nhớ, card mạng) | |
| Driver VAST NFS trên mọi máy (có hoặc không) | |
| Tùy chọn mount (nconnect, remoteports, spread, đọc trước) | |
| Đã gỡ QoS (có hoặc không) | |
| Tên kế hoạch kiểm thử và công cụ | |
| Đã chạy vperfcheck (có hoặc không, số liệu) | |

| Mục tiêu | Mức đích | Số liệu ổn định | Độ dao động | Số vòng với cài đặt tốt nhất | Đạt hay không đạt | Bị giới hạn bởi | Ghi chú |
|---|---|---|---|---|---|---|---|
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |

---

<a id="13-known-limits-of-2118"></a>

## 13. Giới hạn đã biết của 2.1.18

Các giới hạn dưới đây vẫn còn. Mỗi giới hạn được theo dõi trong Notion của dự án. Xem CHANGELOG để biết phiên bản sau
đã sửa gì.

- **Mỗi lần chỉ chạy một kế hoạch kiểm thử.** Màn hình cổ điển cũng từ chối bắt đầu kiểm thử khi một kế hoạch đang chạy.
- **iperf3 chỉ đo tốc độ giữa các máy.** Kiểm tra đường mạng chạy iperf3 (4 luồng dữ liệu, 5 giây) giữa các máy. Bước
  này chưa đo mạng dữ liệu từ mỗi máy tới một địa chỉ CNode.
- **Một vài thông báo vẫn bằng tiếng Anh.** Từ 2.1.18, nhật ký chạy, các dòng **Lý do** (Why) và các chi tiết kiểm tra
  thường gặp hiển thị bằng ngôn ngữ của bạn. Lệnh, tên máy, tên cổng và tên tệp được giữ nguyên, còn các thông báo ít
  gặp hơn của ứng dụng (một số lý do gợi ý và chi tiết kiểm tra) vẫn bằng tiếng Anh. Bản dịch vẫn cần người bản ngữ
  rà soát.
- **Việc dọn dẹp site sẽ dừng nếu bạn tải lại trang của nó.** Việc gỡ vùng kiểm thử khỏi cluster chỉ chạy khi trang
  **Dọn dẹp** (Clean up) đang mở. Bài kiểm thử, lần kiểm tra và vperfcheck vẫn chạy tiếp.
- **Bản trình bày (deck) hiển thị hình vẽ các màn hình**, không phải ảnh chụp màn hình.
