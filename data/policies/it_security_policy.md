# IT Security Policy

- **Policy ID:** IT-POL-001
- **Version:** 1.0
- **Effective Date:** 2026-01-01
- **Document Type:** it_policy
- **Policy Owner:** Information Technology & Security (InfoSec)
- **Notice:** Sample demonstration policy created for NexusDesk AI. Not an actual company policy.

## Purpose and Scope

This sample IT Security Policy defines mandatory cybersecurity controls for protecting NexusDesk Demo Corp systems, devices, credentials, and confidential data. It applies to all employees, contractors, interns, and third parties granted access to company information systems or data.

## Password and Authentication Standards

- All company accounts must use passwords of at least **14 characters** containing a mix of uppercase letters, lowercase letters, numbers, and special symbols. Passphrases of 4 or more unrelated words are strongly encouraged.
- Passwords must **never** be shared with colleagues, managers, or IT support staff, and must never be stored in plain text documents, spreadsheets, sticky notes, or unencrypted messages.
- **Multi-Factor Authentication (MFA)** is mandatory for all corporate single sign-on (SSO), email, VPN, cloud storage, and administrative accounts. Hardware security keys or authenticator apps are approved; SMS-based MFA is discouraged and disabled for privileged accounts.
- Passwords must be changed immediately if compromise is suspected. Routine forced password rotation is **not** required for MFA-protected accounts unless mandated by a specific regulatory system.
- Employees must use the company-approved password manager to store work credentials.

## Device Security and Acceptable Use

- All company-issued laptops and desktops must have **full-disk encryption** enabled, run approved endpoint detection and response (EDR) software, and receive automatic OS security updates within **7 days** of release (within **48 hours** for critical zero-day patches).
- Devices must be configured to **automatically lock after 5 minutes of inactivity**. Users must manually lock screens whenever stepping away from a device.
- Installing unlicensed, pirated, or unapproved third-party software on company devices is prohibited. Software requests must be submitted through the IT Software Catalog.
- Unencrypted USB flash drives and removable media are prohibited for storing confidential or internal company data.
- Personal devices (BYOD) may access corporate email and chat only if enrolled in the company Mobile Device Management (MDM) profile with device passcode and remote-wipe capability enabled.

## Network, VPN, and Data Handling

- Employees accessing internal company applications, databases, or code repositories from outside the corporate office network must connect through the **company-managed VPN**.
- Public Wi-Fi networks (e.g., cafes, airports, hotels) may only be used with the VPN enabled before transmitting any corporate data.
- Data is classified into three tiers: **Public**, **Internal**, and **Confidential/Restricted** (which includes employee PII, customer records, credentials, and financial data).
- Confidential or Restricted data must **never** be uploaded to unauthorized personal cloud drives, external file-sharing links, or unapproved public generative AI services.

## Phishing and Security Incident Reporting

- Suspected phishing emails must **not** be clicked, replied to, or forwarded to colleagues. Report them immediately using the built-in **Report Phishing** button in email or forward as an attachment to `phishing@nexusdesk-demo.example`.
- Suspected or confirmed security incidents—including lost or stolen devices, unauthorized account access, malware alerts, or accidental data exposure—must be reported to the IT Security Operations Center (SOC) **within 1 hour of discovery** (immediately for active breaches or lost laptops).
- Do not attempt to investigate, wipe, or conceal a potentially compromised device yourself; disconnect it from the network if advised by IT Security and await instructions.

## Exceptions

- Temporary technical exceptions (such as legacy software requiring delayed patching or specialized developer tools) must be submitted via the **InfoSec Exception Request** form with a documented business justification and compensating control.
- Exceptions require written approval from the Chief Information Security Officer (CISO) or delegate and are valid for a maximum of **90 calendar days**, after which they must be re-evaluated or remediated.

## Contact and Escalation Procedure

- **Immediate Security Incidents / Lost or Stolen Devices:** Email `security-incident@nexusdesk-demo.example` or call the 24/7 SOC hotline documented on the intranet (target acknowledgement: **15 minutes** for P1 incidents).
- **Phishing Reports:** `phishing@nexusdesk-demo.example`.
- **Standard IT Access, MFA Resets, or VPN Support:** Contact `it-helpdesk@nexusdesk-demo.example` or submit a ticket through the IT Service Portal.
- **Policy Violations & Appeals:** Escalate to the InfoSec Governance team at `infosec@nexusdesk-demo.example`.
