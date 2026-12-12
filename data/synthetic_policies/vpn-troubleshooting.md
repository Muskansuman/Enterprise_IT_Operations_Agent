---
document_id: POL-VPN-001
title: VPN Troubleshooting Guide
version: 3.1
effective_date: 2026-03-01
access_classification: internal
status: current
---
# VPN Troubleshooting Guide

## Connectivity checks
Before raising a ticket, confirm the laptop has a working internet connection, that the GlobalVPN client is running, and that the employee account is active. Disabled or suspended accounts cannot establish a VPN tunnel.

## Certificate errors
GlobalVPN authenticates the device with a machine certificate. A certificate_expired status means the device certificate must be re-issued by IT Support. Employees cannot renew the certificate themselves. Create a support ticket in the network category with medium priority.

## Outdated client
A client_outdated status means the installed GlobalVPN client is below the minimum supported version 6.2. Employees on managed laptops can update through the Software Center. If the update fails, raise a software ticket with low priority.

## Blocked devices
A blocked status means the device failed a compliance check or is locked. VPN access stays blocked until the device is compliant again. Raise a security ticket with high priority.

## Escalation
If the VPN fails for more than 4 hours and blocks customer work, the ticket priority may be raised to high. See the Support Escalation Matrix.
