GOLDEN GENERATION SACCO - VERCEL PACKAGE V12 + GITHUB PIPELINE

APPLICATION TYPE
Static HTML application with three portal entry pages and one shared Supabase project.

FILES ADDED FOR THE PIPELINE
- .github/workflows/validate.yml: runs validation on pushes and pull requests targeting main.
- scripts/validate_project.py: checks required pages, portal markers, homepage routes and Vercel configuration.

GITHUB + VERCEL FLOW
1. Push this project to a GitHub repository.
2. Connect that repository to the existing Vercel project for V12.
3. Set the Vercel production branch to main and the framework preset to Other.
4. Leave the build command empty and use the project root as the output directory (./).
5. GitHub Actions runs the structural checks on pushes and pull requests to main.
6. Vercel creates preview deployments for branches/pull requests and production deployments from main when its Git integration is connected.

IMPORTANT
- This workflow performs basic structural checks only; it does not prove that authentication, permissions, database policies, RPC functions, or financial calculations are correct.
- Do not put Supabase service-role keys, database passwords, or other secrets in browser HTML or GitHub.
- Keep the existing Supabase project and database. Do not create a replacement database for this pipeline.
- Confirm the existing Vercel environment settings and Supabase configuration before deploying.
- The profile-editing SQL mentioned in the original README is not included in this ZIP. Do not run guessed SQL.
