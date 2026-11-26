# Payments Gateway SRS

## Functional requirements
* **REQ-1.** The system shall reject a payment when the card number fails the Luhn check and shall return error code E-102.
* **REQ-2.** The gateway shall process refunds as appropriate and in a timely manner.
* **REQ-3.** Payment data shall be stored in a MySQL database running in Docker containers on Kubernetes.
* **REQ-4.** The user interface shall be user-friendly and intuitive.
* **REQ-5.** The settlement report format is TBD.
* **REQ-6.** The system shall support credit cards, debit cards, wallets, etc.
* **REQ-7.** The payment timeout is 30 seconds.
* **REQ-8.** A payment shall time out after 60 seconds without confirmation.

## Non-functional requirements
* **NFR-1.** The system shall be highly available and scalable.
* **NFR-2.** The API shall respond within 300 ms for 95% of requests at 200 requests per second.
