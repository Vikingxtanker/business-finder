# GitHub Repository Audit: `atharvaarbat/gym-management`

**Repository:** https://github.com/atharvaarbat/gym-management  
**Default branch:** `main`  
**Last pushed:** 2026-06-20  
**License:** **None** (`license: null` in GitHub API)  
**Stars:** 4 | **Forks:** 1  
**Homepage:** https://gym-prisma.vercel.app  
**Audited:** 2026-12-30 (read-only, no modifications, no deployment)

---

## 1. Project Structure

### Technology Stack

| Layer | Technology |
|-------|-----------|
| Framework | Next.js 15.3.8 (App Router) |
| Language | TypeScript 5.x |
| Styling | Tailwind CSS v4, ShadCN UI (Radix UI primitives) |
| ORM/Database | Prisma 6.x, PostgreSQL |
| Auth | None implemented (README claims JWT) |
| State | React hooks, `localStorage`, `react-cookie` |
| Deployment | Vercel (advertised), Docker (optional) |

### Directory Layout

```
gym-management/
├── prisma/
│   ├── schema.prisma              # Prisma data model
│   └── migrations/                # 11 SQL migration files
├── src/
│   ├── app/
│   │   ├── layout.tsx             # Root layout (ThemeProvider, CookiesProvider)
│   │   ├── page.tsx               # Redirects to /dashboard
│   │   ├── login/page.tsx         # Login page (renders LoginForm)
│   │   ├── user/                  # Member-facing dashboard
│   │   │   ├── layout.tsx         # Client-side auth guard (localStorage only)
│   │   │   ├── page.tsx           # Member dashboard
│   │   │   ├── workout/           # Exercise browsing
│   │   │   └── _components/       # UserDetails, Header, AttendanceSum, Sales
│   │   └── (sidebar)/             # Admin dashboard routes
│   │       ├── layout.tsx         # Sidebar + OTP wrapper
│   │       ├── dashboard/         # Dashboard (data.json = unrelated project tasks)
│   │       ├── members/           # Member CRUD
│   │       ├── sales/             # Sales/invoice management
│   │       ├── services/          # Service CRUD
│   │       ├── attendance/        # Attendance check-in
│   │       ├── enquiries/         # Lead management
│   │       ├── todo/              # To-do (localStorage only)
│   │       ├── diet/              # Diet charts (stub)
│   │       ├── fitness-record/    # Duplicates sales page (copy-paste error)
│   │       └── tools/             # BMI/BMR/WHR calculators
│   ├── components/                # ShadCN UI + custom components
│   ├── lib/                       # prisma.ts, utils.ts
│   └── hooks/                     # use-loading, use-mobile, use-toast
├── action/                        # Next.js Server Actions
│   ├── auth.action.ts             # Login, ChangePassword
│   ├── member.action.ts           # Member CRUD
│   ├── sales.action.ts            # Sales/invoice logic
│   ├── service.action.ts          # Service CRUD
│   ├── attendance.action.ts       # Attendance CRUD
│   ├── enquiries.action.ts        # Enquiry CRUD
│   ├── exercise.action.ts         # Exercise CRUD
│   ├── exercise.2.action.ts       # Static JSON exercise importer
│   ├── food-item.action.ts        # Food item CRUD
│   └── exercises.json             # Static exercise data
└── public/exercises/              # Exercise images + JSON metadata
```

---

## 2. Feature Verification

| Advertised Feature (README) | Status | Implementation Files | Assessment |
|----------------------------|--------|---------------------|------------|
| Member Management (register, view, edit, delete) | ✅ Fully implemented | `src/action/member.action.ts`, `src/app/(sidebar)/members/` | Full CRUD via server actions |
| Attendance (mark, view daily, summary) | ✅ Fully implemented | `src/action/attendance.action.ts`, `src/app/(sidebar)/attendance/page.tsx` | Check-in + history |
| Exercise & Workout Management | ⚠️ Partially | `src/action/exercise.action.ts`, `src/app/(sidebar)/exercise-iput/` | Exercises imported from static JSON; no workout assignment UI |
| Diet Management | ❌ UI only / stub | `src/app/(sidebar)/diet/page.tsx` | Page has navigation links only, no create/view diet logic |
| Sales & Invoicing | ⚠️ Partially | `src/action/sales.action.ts`, `src/app/(sidebar)/sales/` | Sales CRUD works; **invoice page does not exist** (404) but sales page links to `/invoices/${id}` |
| Enquiry Management | ✅ Fully implemented | `src/action/enquiries.action.ts`, `src/app/(sidebar)/enquiries/` | Full CRUD with follow-up dates |
| Services | ✅ Fully implemented | `src/action/service.action.ts`, `src/app/(sidebar)/services/` | Full CRUD |
| Dashboard & Analytics | ⚠️ Partially | `src/app/(sidebar)/dashboard/page.tsx`, `data.json` | `data.json` contains unrelated project-management tasks (not gym data) |
| Custom tools (BMI, BMR, WHR) | ✅ Fully implemented | `src/app/(sidebar)/tools/_components/` | Three calculator components |
| To-Do tracker | ⚠️ UI only / mock | `src/app/(sidebar)/todo/page.tsx` | Stores in `localStorage`, not database |
| Birthday tracking | ✅ Partially | `src/action/member.action.ts` (`GetMembersWithTodaysBirthday`) | Server action exists, no UI page found |
| Invoice generation | ❌ Not implemented | `src/app/(sidebar)/sales/page.tsx` references `/invoices/${id}` but route does not exist | Broken link |

**Critical finding:** The README advertises features (invoices, JWT auth, diet plans, multi-gym) that either don't exist or are stubs.

---

## 3. Authentication and Security — CRITICAL VULNERABILITIES

### 3.1 No JWT Despite README Claim
**File:** `README.md` claims "Auth & Session: JWT-based authentication"  
**Reality:** No JWT implementation exists anywhere in the codebase. No `jsonwebtoken` package, no `jose`, no `next-auth`, no `better-auth`. The `package.json` has no auth library.

### 3.2 Plaintext Password Storage
**File:** `src/action/auth.action.ts`, lines 10-18  
```typescript
const member = await prisma.member.findFirst({
  where: {
    phone: BigInt(phone),
    password: password,   // PLAINTEXT COMPARISON
  },
});
```
Passwords are stored and compared in **plaintext**. No hashing (bcrypt, argon2, scrypt) is used.

### 3.3 Default Hardcoded Password
**File:** `prisma/schema.prisma`, Member model  
```prisma
password String @default("Test@12345")
```
Every new member gets the default password `Test@12345` unless explicitly changed. This is a massive credential-security risk.

### 3.4 Client-Side Only "Session"
**File:** `src/app/user/layout.tsx`  
```typescript
const member_id = localStorage.getItem('member_id')
if (member_id == '' || member_id == null) {
  window.location.href = '/login'
  return
}
```
Authentication is enforced **entirely on the client** via `localStorage`. There is no server-side middleware, no session cookies (HTTP-only, Secure, SameSite), and no JWT validation. Any user can bypass this by setting `localStorage.member_id` in the browser console.

**File:** `src/components/login-form.tsx`  
```typescript
localStorage.setItem('member_id', res.id ? res.id : '')
window.location.href = '/user'
```
The server action returns `{ success: true, id }`, and the client blindly stores the ID in `localStorage`. No token, no expiration, no signature.

### 3.5 Hardcoded OTP PIN
**File:** `src/components/custom/OTP.tsx`  
```typescript
if (value === '0987') {
  return <>{children}</>;
}
```
A hardcoded PIN `0987` gates access to unknown functionality. This is a trivial bypass.

### 3.6 No Authorization / Role Separation
There is no `role` field on any model. All authenticated users (members and admins) share the same `Member` model. The `/user/` routes (member dashboard) and `/(sidebar)/` routes (admin dashboard) are not separated by role — only by URL path, which is trivially bypassable.

### 3.7 No Input Sanitization
Phone numbers are cast to `BigInt` without format validation beyond length check. Passwords are passed directly to Prisma without sanitization.

### 3.8 No CSRF, No Rate Limiting, No Secrets Management
- No CSRF tokens on server actions
- No rate limiting on login (brute-force vulnerable)
- No `.env.example` found in the repository (README references it but it doesn't exist)
- `DATABASE_URL` and `DIRECT_URL` are required env vars but not documented with defaults

---

## 4. Database Schema Audit

**File:** `prisma/schema.prisma`

### Models and Relationships

| Model | Fields | Relationships |
|-------|--------|---------------|
| `Member` | id, name, email?, memberCode (unique), phone (BigInt), password, address?, DOB (String), reviewDone, gender, DOJ (String), createdAt, updatedAt | sales[], attendance[], fitness[] |
| `Services` | id, name, description?, price (Int), duration (Int months), createdAt, updatedAt | sales[] |
| `Sales` | id, member_id, service_id, description?, discount (Int), amount (Int), paid (Int), startDate (String), endDate (String), createdAt, updatedAt | member, service |
| `Attendance` | id, member_id, date (String), time (String), createdAt, updatedAt | member |
| `FitnessRecord` | id, member_id, date (String), weight, height, chest?, abs?, hips?, thighs?, treadmill?, chestPress?, latPulldown?, squats?, sitAndReach?, createdAt, updatedAt | member |
| `Enquiry` | id, name, phone (BigInt), followupDate?, message?, type (EnquiryType), createdAt, updatedAt | — |
| `ToDo` | id, title, completed, isDeleted, createdAt, updatedAt | — |
| `FoodItems` | id, name, calories, recipe?, protein?, carbs?, fats?, createdAt, updatedAt | — |
| `Exercise` | id, json_id, name, force?, level?, mechanic?, equipment?, primaryMuscle[], secondaryMuscle[], instructions[], category?, images[], createdAt, updatedAt | — |

**Enums:** `Gender` (male, female, other), `EnquiryType` (call, walkin, instagram, whatsapp)

### Critical Database Issues

| Issue | Location | Severity |
|-------|----------|----------|
| **Dates stored as String** | `Member.DOB`, `Member.DOJ`, `Sales.startDate`, `Sales.endDate`, `Attendance.date` | High — prevents native date queries, enables invalid date strings, breaks indexing |
| **Phone as BigInt** | `Member.phone` (BigInt), `Enquiry.phone` (BigInt) | Medium — loses leading zeros, breaks international formats (+91), cannot store `0` prefix |
| **No cascade on member delete** | `prisma.schema.prisma` | High — deleting a Member leaves orphaned Sales, Attendance, FitnessRecords |
| **String-based date comparison** | `src/action/sales.action.ts` `GetSalesEndingInXdays` | High — compares `endDate` as String against `format()` output, fragile |
| **No unique constraint on phone** | `prisma.schema.prisma` | Medium — duplicate members can share phone numbers |
| **Default password "Test@12345"** | `prisma.schema.prisma` | Critical — weak default credential for all members |
| **No gym_id / multi-tenancy** | All models | Critical — no data isolation between different gyms using the same instance |
| **Overtime column name** | `Sales.member_id`, `Sales.service_id` | Low — inconsistent naming (snake_case vs camelCase elsewhere) |

### Migration Risks
- 11 migration files exist but no production rollout strategy documented
- `migration_lock.toml` present (good)
- No seed file for initial services/plans

---

## 5. Gym-Specific Workflow Audit

| Workflow | Status | Details |
|----------|--------|---------|
| Member registration | ✅ Works | `AddMember` server action with validation, `members/new/page.tsx` |
| Membership plans (Services) | ✅ Works | `AddService`, name/price/duration in months |
| Membership purchase (Sales) | ✅ Works | `AddSales` calculates `endDate = startDate + duration months` |
| Renewals | ⚠️ Partially | No dedicated renewal flow; creates a new Sale record |
| Expiry tracking | ⚠️ Partially | `GetAllActiveSale` filters by date; `Sales.tsx` shows active/expired |
| Attendance check-in | ✅ Works | `AddAttendance` prevents duplicate same-day entries |
| Fee collection / partial payments | ⚠️ Partially | `paid` and `discount` fields tracked; `dueAmount` computed; no payment gateway integration |
| Invoices | ❌ Not implemented | `sales/page.tsx` links to `/invoices/${id}` but route does not exist (404) |
| WhatsApp invoice send | ⚠️ Mock | `sales/page.tsx` builds `wa.me` URL manually; no API, no template |
| Enquiries & follow-ups | ✅ Works | `AddEnquiry`, `GetEnquiryByFollowupDate`, type enum (call/walkin/instagram/whatsapp) |
| Trainer workflows | ❌ Not implemented | No trainer model, no workout assignment to members |
| Diet plans | ❌ Not implemented | `diet/page.tsx` is a stub with no create/view logic |
| Birthday tracking | ⚠️ Server action only | `GetMembersWithTodaysBirthday` exists; no UI page |
| BMI/BMR/WHR calculators | ✅ Works | Client-side calculators in `tools/_components/` |

---

## 6. India-Specific Requirements

| Requirement | Status | Details |
|-------------|--------|---------|
| INR currency | ❌ Not supported | No currency field; amounts stored as raw `Int` |
| Indian phone numbers | ⚠️ Partial | Validates 10 digits only; no `+91` prefix support; BigInt loses leading zeros |
| GST invoices | ❌ Not implemented | No GSTIN, no GST rate, no invoice generation at all |
| Indian date format | ✅ Supported | `dd-MM-yyyy` used consistently |
| WhatsApp integration | ⚠️ Partial | Manual `wa.me` URL builder in `sales/page.tsx`; no WhatsApp Business API |
| Rupee symbol (₹) | ❌ Not used | No currency formatting |

---

## 7. Production Readiness

| Area | Status | Issues |
|------|--------|--------|
| Deployment | ⚠️ Partial | Vercel advertised; no `vercel.json`, no Dockerfile in tree, no `.env.example` |
| PostgreSQL hosting | ❌ Not configured | `DATABASE_URL` required but no documentation/defaults |
| Backups | ❌ Not implemented | No backup scripts, no pg_dump automation |
| Logging | ❌ Not implemented | `console.log` used for debugging; no structured logging (winston/pino) |
| Error handling | ⚠️ Partial | Server actions use try/catch but return generic errors; no error boundaries |
| Performance | ⚠️ Partial | `getAllMembersWithActiveSale` fetches ALL sales then filters in JS (O(n) memory) |
| Mobile responsiveness | ⚠️ Partial | Tailwind used, but no `use-mobile` hook applied to critical layouts |
| Multi-gym isolation | ❌ Not implemented | No `gym_id` on any table; single-tenant by design |
| HTTPS / security headers | ❌ Not configured | `next.config.ts` is empty |
| Environment variables | ❌ Missing | `.env.example` referenced in README but does not exist in repo |

---

## 8. Licensing

**File:** GitHub API response — `"license": null`

**There is no license file in this repository.** Under copyright law, this means:
- The repository is **All Rights Reserved** by default
- Commercial reuse, modification, or distribution is **not explicitly permitted**
- You cannot legally use this code for a commercial client project without obtaining a license from the copyright holder (Atharva Arbat)

This is a **critical blocker** for commercial use.

---

## 9. Demo Readiness (Fake Data)

To create a safe demonstration:
1. **Low effort:** Seed the database with fake members, services, and sales using Prisma seed script
2. The `postinstall` script runs `prisma generate` but there is no `prisma/seed.ts`
3. Demo data would need: 10-20 members, 5-10 services, 15-30 sales records, attendance entries
4. No code changes needed for basic demo — just seed data
5. For a polished demo, fix the broken invoice route and diet stub first

**Minimum changes for demo:**
- Add `.env.example` with placeholder `DATABASE_URL`
- Create `prisma/seed.ts` with realistic Indian gym data
- (Optional) Fix the invoice route 404

---

## Overall Assessment

### Critical Blockers
1. **No license** — Commercial use is not legally permitted without permission from the copyright holder
2. **Plaintext passwords** with default `Test@12345` — Critical security vulnerability
3. **Client-side-only authentication** (localStorage) — Trivially bypassable, no server-side session
4. **No multi-gym data isolation** — Cannot serve multiple gym customers from one deployment
5. **Missing invoice page** — Core advertised feature broken (404)
6. **Dates stored as Strings** — Data integrity and query fragility

### Features Safe to Demonstrate
- Member CRUD (register, view, edit, delete)
- Service CRUD (add gym services with price/duration)
- Sales/membership purchase (with due-amount tracking)
- Attendance check-in and history
- Enquiry management with follow-up dates
- BMI/BMR/WHR health calculators
- To-do list (localStorage-based, single-user)

### Estimated Implementation Complexity
| Fix | Complexity |
|-----|-----------|
| Add LICENSE file | Low |
| Add bcrypt password hashing | Low |
| Add server-side session middleware (JWT or session cookies) | Medium |
| Fix dates from String to DateTime | Medium (requires migration) |
| Add gym_id multi-tenancy | High (schema + all queries) |
| Implement invoice page | Medium |
| Add GST/INR support | Medium |
| Add WhatsApp Business API | Medium |
| Implement diet plans end-to-end | Medium |
| Add proper logging/error handling | Medium |

### Recommended Minimum Viable Version for a Small Independent Gym
If you obtain a license from the author:
1. Fix authentication (bcrypt + server-side sessions)
2. Fix the invoice route
3. Seed demo data
4. Deploy on Vercel + managed PostgreSQL

**Suitable for commercial client project? NO — not in current state.** The lack of a license alone makes it unsuitable. Even with a license, the security vulnerabilities (plaintext passwords, client-side auth) make it inappropriate for handling real customer data without significant remediation.