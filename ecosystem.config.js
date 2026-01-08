module.exports = {
  apps: [
    {
      name: 'api',
      script: '.venv/bin/uvicorn',
      args: 'api.main:app --host 0.0.0.0 --port 8000',
      cwd: '/home/ec2-user/InPerson-ReviewSys', // Update this path to your actual deployment path
      interpreter: '.venv/bin/python',
      instances: 1,
      exec_mode: 'fork',
      env: {
        NODE_ENV: 'production',
        PYTHONUNBUFFERED: '1',
      },
      error_file: './logs/api-error.log',
      out_file: './logs/api-out.log',
      log_file: './logs/api-combined.log',
      time: true,
      autorestart: true,
      watch: false,
      max_memory_restart: '1G',
      merge_logs: true,
      // Restart on file changes (optional, set to false in production)
      ignore_watch: ['node_modules', 'logs', '.git'],
    },
    {
      name: 'ui',
      // Option 1: Using serve (install globally: npm install -g serve)
      script: 'serve',
      args: '-s ui/build -l 3000',
      // Option 2: Using npx serve (no global install needed)
      // script: 'npx',
      // args: 'serve -s ui/build -l 3000',
      // Option 3: Using Python HTTP server (if serve is not available)
      // script: '.venv/bin/python',
      // args: '-m http.server 3000 --directory ui/build',
      cwd: '/home/ec2-user/InPerson-ReviewSys', // Update this path to your actual deployment path
      instances: 1,
      exec_mode: 'fork',
      env: {
        NODE_ENV: 'production',
        PORT: 3000,
      },
      error_file: './logs/ui-error.log',
      out_file: './logs/ui-out.log',
      log_file: './logs/ui-combined.log',
      time: true,
      autorestart: true,
      watch: false,
      max_memory_restart: '500M',
      merge_logs: true,
    },
  ],
};

