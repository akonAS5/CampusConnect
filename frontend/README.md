# CampusConnect frontend

React/Vite frontend for the existing Flask API. It intentionally uses the existing demo user id and does not add authentication.

## Run

```powershell
cd frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Set `VITE_API_BASE_URL` to the deployed Flask API URL when the backend is not running on `http://localhost:10000`.

## Vercel deployment

The repository-root [vercel.json](../vercel.json) is configured for a frontend located in `frontend/`. In Vercel, keep the project root at the repository root and add:

```text
VITE_API_BASE_URL=https://<your-render-service>.onrender.com/api
VITE_DEMO_USER_ID=usr_101
VITE_DEMO_USER_NAME=Maya Lin
VITE_DEMO_USER_EMAIL=maya.lin@campus.edu
```

Use the exact HTTPS Render URL; do not add a trailing slash. Vercel should use the generated `npm --prefix frontend run build` command and `frontend/dist` output directory from `vercel.json`. The SPA rewrite keeps direct navigation working.

The Flask service must allow the Vercel origin through CORS. The current backend permits all origins and supports `GET, POST, PATCH, DELETE, OPTIONS`, which covers the frontend requests.

The app refreshes event and registration data every eight seconds. Registration and cancellation buttons lock while their request is in flight, and all API conflict responses (duplicate, full, or closed event) are shown to the user and followed by a refresh. `VITE_DEMO_USER_ID` is optional and must be a real UUID; when it is empty or does not match `/api/users`, the first user returned by the backend is selected automatically.
