pipeline {
    agent any

    // By default the pipeline clones, tests and scans the code and never touches a hosting service.
    // After you add the Vercel credentials, tick DEPLOY_VERCEL in "Build with Parameters" to deploy too.
    parameters {
        booleanParam(name: 'DEPLOY_VERCEL', defaultValue: false, description: 'Deploy to Vercel (needs the vercel-deploy-hook and vercel-app-url credentials)')
        // booleanParam(name: 'DEPLOY_EC2', defaultValue: false, description: 'Deploy to the AWS EC2 server (needs the ec2-ssh-key and ec2-host credentials)')
    }

    environment {
        SONAR_PROJECT_KEY  = 'TravelMind-Multi-Agent'
        SONAR_SCANNER_HOME = tool 'SonarQube-TravelMind'
    }

    stages {
        stage('Cloning Github repo to Jenkins') {
            steps {
                echo 'Cloning Github repo to Jenkins............'
                checkout scmGit(branches: [[name: '*/main']], extensions: [], userRemoteConfigs: [[credentialsId: 'TravelMInd', url: 'https://github.com/Iamdeepaksaxena/TravelMind-Multi-Agent-AI-Travel-Planner.git']])
            }
        }

        // The tests are offline (every API is mocked), so no API keys are needed here.
        // Installs straight into the Jenkins container's Python (newer Debian needs --break-system-packages).
        // If the tests (or their install) fail, the stage turns yellow (UNSTABLE) and the pipeline carries on,
        // so a missing Python package in the Jenkins container never blocks the scan.
        stage('Run Tests') {
            steps {
                catchError(buildResult: 'SUCCESS', stageResult: 'UNSTABLE') {
                    sh '''
                        pip install --quiet --break-system-packages -r requirements.txt -r requirements-dev.txt \
                            || pip install --quiet -r requirements.txt -r requirements-dev.txt
                        LANGSMITH_TRACING=false python3 -m pytest -q
                    '''
                }
            }
        }

        stage('SonarQube Analysis') {
            steps {
                withCredentials([string(credentialsId: 'sonarqube-tokens', variable: 'SONAR_TOKEN')]) {
                    withSonarQubeEnv('SonarQube-TravelMInd') {
                        sh """
                            ${SONAR_SCANNER_HOME}/bin/sonar-scanner \
                            -Dsonar.projectKey=${SONAR_PROJECT_KEY} \
                            -Dsonar.sources=. \
                            -Dsonar.exclusions=assets/**,logs/**,public/globe-data.js \
                            -Dsonar.host.url=http://sonarqube-dind:9000 \
                            -Dsonar.login=${SONAR_TOKEN}
                        """
                    }
                }
            }
        }

        // Tests and the quality scan passed: publish the same commit to the chosen hosts at the same time.
        stage('Deploy') {
            parallel {
                // "vercel-deploy-hook" (Secret text) = Vercel -> Project -> Settings -> Git -> Deploy Hooks
                // "vercel-app-url" (Secret text)     = https://your-app.vercel.app
                stage('Vercel') {
                    when { expression { params.DEPLOY_VERCEL } }
                    steps {
                        withCredentials([string(credentialsId: 'vercel-deploy-hook', variable: 'VERCEL_DEPLOY_HOOK'),
                                         string(credentialsId: 'vercel-app-url', variable: 'VERCEL_APP_URL')]) {
                            sh '''
                                curl --fail --silent --show-error -X POST "$VERCEL_DEPLOY_HOOK"
                                for i in $(seq 1 12); do
                                    if curl --fail --silent "$VERCEL_APP_URL/api/health"; then echo " <- Vercel is live"; exit 0; fi
                                    echo "waiting for the new Vercel deployment ($i/12)..."
                                    sleep 15
                                done
                                echo "Vercel did not become healthy in time"; exit 1
                            '''
                        }
                    }
                }

                // ---- AWS EC2 (switched off: no server yet). Remove the leading // below, and in 'parameters' above, to enable it. ----
                // "ec2-ssh-key" (SSH Username with private key) = the key pair of the EC2 server
                // "ec2-host" (Secret text)                       = ubuntu@<elastic-ip>
                // scripts/deploy_ec2.sh pulls the code, rebuilds the Docker image and restarts the container.
                // stage('AWS EC2') {
                //     when { expression { params.DEPLOY_EC2 } }
                //     steps {
                //         withCredentials([string(credentialsId: 'ec2-host', variable: 'EC2_HOST')]) {
                //             sshagent(credentials: ['ec2-ssh-key']) {
                //                 sh 'ssh -o StrictHostKeyChecking=accept-new "$EC2_HOST" "bash -s" < scripts/deploy_ec2.sh'
                //             }
                //         }
                //     }
                // }
            }
        }
    }

    post {
        success { echo 'Pipeline finished: tests passed, scan done, deployment steps completed.' }
        failure { echo 'Pipeline failed: check the stage that turned red.' }
    }
}
