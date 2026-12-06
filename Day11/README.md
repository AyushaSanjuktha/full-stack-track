# Day 11 – Ticket Management Frontend

## Overview
Day 11 focuses on building a React frontend and connecting it to the existing FastAPI Ticket API.

## Project Structure
- `ticket-ui/` – React, TypeScript and Vite frontend.
- `ticket-ui/src/pages/` – Ticket list, create ticket and ticket details pages.
- `ticket-ui/src/components/` – Reusable UI components.
- `ticket-ui/src/api/` – API communication.

## Features
- View tickets.
- Filter tickets by status and priority.
- Navigate through ticket pages.
- Create tickets with form validation.
- View ticket details.
- Add and view comments.
- Update ticket status.
- Handle invalid ticket IDs and API errors.

## Technologies
- React
- TypeScript
- Vite
- React Router
- FastAPI backend

## Validation
- Production build: Passed.
- TypeScript compilation: Passed.
- Oxlint: 0 errors, 2 warnings.

## Run the Frontend
From the `Day11/ticket-ui` directory:

```bash
npm install
npm run dev
Configure the backend API URL using the local .env file. Refer to .env.example for the required variable.
